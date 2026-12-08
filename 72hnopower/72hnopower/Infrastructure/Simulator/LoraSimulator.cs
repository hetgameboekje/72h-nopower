using System.Threading.Channels;
using _72hnopower.Domain;
using _72hnopower.Infrastructure.Decoders;
using _72hnopower.Infrastructure.Ingest;
using _72hnopower.Infrastructure.Security;

namespace _72hnopower.Infrastructure.Simulator;

public sealed class SimulatorOptions
{
    public int HeartbeatSeconds { get; set; } = 20;
    public int HistoryHours { get; set; } = 14;
    public string[] OfflineNodes { get; set; } = ["P13"];
    public int RandomAlertSeconds { get; set; } = 90;
    public int Seed { get; set; } = 72;
}

/// <summary>
/// Speelt 16 palen na met vaste dummydata (leerdoel 3: testen en demonstreren zonder hardware).
/// Maakt echte binaire LoRa-pakketten met handtekening, zodat de hele verwerkingsketen meedraait.
/// Werkt ook als uitgaand kanaal: palen sturen na 1–5 s een ontvangstbevestiging terug.
/// </summary>
public sealed class LoraSimulator(
    SimulatorOptions options,
    INodeRepository nodes,
    IStatusRepository status,
    HmacSignatureService signer,
    IClock clock,
    ILogger<LoraSimulator> log) : IIngestAdapter, IOutboundChannel
{
    private readonly Channel<Envelope> _queue = Channel.CreateUnbounded<Envelope>();
    private readonly Dictionary<string, SimNode> _sim = new();
    private readonly Random _rnd = new(options.Seed);
    private readonly Lock _lock = new();

    public string Name => "Simulator (LoRa-mesh)";

    // Startwaarden uit de mockup: accu %, drukteniveau, accuverbruik %/uur.
    private static readonly Dictionary<string, (double Battery, int Crowd, double Drain)> Profiles = new()
    {
        ["P01"] = (78, 55, 1.6), ["P02"] = (64, 50, 2.0), ["P03"] = (81, 28, 1.3), ["P04"] = (55, 8, 2.2),
        ["P05"] = (70, 26, 1.8), ["P06"] = (62, 7, 1.9), ["P07"] = (21, 24, 3.4), ["P08"] = (88, 6, 0.9),
        ["P09"] = (74, 9, 1.4), ["P10"] = (59, 58, 2.4), ["P11"] = (67, 27, 1.7), ["P12"] = (72, 8, 1.5),
        ["P13"] = (34, 5, 2.0), ["P14"] = (18, 9, 3.7), ["P15"] = (83, 7, 1.1), ["P16"] = (91, 6, 0.8)
    };

    private sealed class SimNode
    {
        public required Node Node;
        public double Battery, Drain;
        public int CrowdBase, LastShown;
        public uint Seq;
        public byte DrinkCount;
    }

    public void Initialise()
    {
        foreach (var n in nodes.All())
        {
            var p = Profiles.GetValueOrDefault(n.Id, (75, 10, 1.5));
            var st = status.Get(n.Id);
            _sim[n.Id] = new SimNode
            {
                Node = n, Battery = st.BatteryPercent ?? p.Battery, Drain = p.Drain, CrowdBase = p.Crowd,
                Seq = st.HighestSequence, LastShown = st.LastShownMessageId
            };
        }
    }

    /// <summary>Vult de eerste keer de geschiedenis sinds de uitval (grafieken, meldingen).</summary>
    public DateTimeOffset SeedHistory()
    {
        var now = clock.Now;
        var start = now.AddHours(-options.HistoryHours);
        foreach (var s in _sim.Values)
        {
            var battery = s.Battery + s.Drain * options.HistoryHours;
            var offlineAt = options.OfflineNodes.Contains(s.Node.Id) ? now.AddHours(-2.6) : now.AddMinutes(-1);
            for (var t = start; t < offlineAt; t = t.AddMinutes(30))
            {
                var hoursIn = (t - start).TotalHours;
                var crowd = (int)Math.Max(0, s.CrowdBase * Math.Min(1, 0.25 + hoursIn / options.HistoryHours) + _rnd.Next(-3, 4));
                Enqueue(s, t, MessageType.Heartbeat,
                    HeartbeatV1Decoder.Encode((int)Math.Round(Math.Min(100, battery - s.Drain * hoursIn)), Millivolt(battery - s.Drain * hoursIn), crowd, 0));
            }
        }
        Alert("P10", AlertKind.MedischeHulp, 1, now.AddMinutes(-14));
        Alert("P01", AlertKind.Drinkwater, 1, now.AddMinutes(-31));
        Alert("P01", AlertKind.Drinkwater, 4, now.AddMinutes(-17));
        Alert("P12", AlertKind.Vervoer, 1, now.AddMinutes(-48));
        log.LogInformation("Simulator: geschiedenis van {Hours} uur aangemaakt", options.HistoryHours);
        return start;
    }

    public async IAsyncEnumerable<Envelope> ReadAsync([System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken ct)
    {
        _ = Task.Run(() => LiveLoopAsync(ct), ct);
        await foreach (var e in _queue.Reader.ReadAllAsync(ct)) yield return e;
    }

    private async Task LiveLoopAsync(CancellationToken ct)
    {
        var lastAlert = clock.Now;
        var timer = new PeriodicTimer(TimeSpan.FromSeconds(options.HeartbeatSeconds));
        do
        {
            foreach (var s in _sim.Values.Where(s => !options.OfflineNodes.Contains(s.Node.Id)))
            {
                s.Battery = Math.Max(0, s.Battery - s.Drain * options.HeartbeatSeconds / 3600.0);
                var crowd = Math.Max(0, s.CrowdBase + _rnd.Next(-4, 5));
                Enqueue(s, clock.Now, MessageType.Heartbeat,
                    HeartbeatV1Decoder.Encode((int)Math.Round(s.Battery), Millivolt(s.Battery), crowd, s.LastShown));
                await Task.Delay(_rnd.Next(50, 300), ct); // palen sturen niet precies tegelijk
            }
            if (options.RandomAlertSeconds > 0 && (clock.Now - lastAlert).TotalSeconds > options.RandomAlertSeconds)
            {
                lastAlert = clock.Now;
                var busy = _sim.Values.Where(s => !options.OfflineNodes.Contains(s.Node.Id)).OrderByDescending(s => s.CrowdBase + _rnd.Next(30)).First();
                var kind = (AlertKind)_rnd.Next(1, 5);
                Alert(busy.Node.Id, kind, kind == AlertKind.Drinkwater ? ++busy.DrinkCount : 1, clock.Now);
            }
        } while (await timer.WaitForNextTickAsync(ct));
    }

    public Task SendAsync(OutboundMessage message, IReadOnlyList<string> nodeIds, CancellationToken ct)
    {
        foreach (var id in nodeIds)
        {
            if (options.OfflineNodes.Contains(id) || !_sim.TryGetValue(id, out var s)) continue; // geen route: geen bevestiging
            var delay = _rnd.Next(800, 5000);
            _ = Task.Run(async () =>
            {
                await Task.Delay(delay, CancellationToken.None);
                s.LastShown = message.Id;
                Enqueue(s, clock.Now, MessageType.Ack, AckV1Decoder.Encode(message.Id, shown: true));
            }, CancellationToken.None);
        }
        return Task.CompletedTask;
    }

    private void Alert(string nodeId, AlertKind kind, int count, DateTimeOffset at)
    {
        if (_sim.TryGetValue(nodeId, out var s)) { if (kind == AlertKind.Drinkwater) s.DrinkCount = (byte)count; Enqueue(s, at, MessageType.Alert, AlertV1Decoder.Encode(kind, count)); }
    }

    private void Enqueue(SimNode s, DateTimeOffset at, MessageType type, byte[] payload)
    {
        uint seq;
        lock (_lock) seq = ++s.Seq;
        var packet = LoraPacketCodec.EncodeInbound(s.Node.Number, seq, at, type, payload, b => signer.SignForNode(s.Node.Id, b));
        var env = LoraPacketCodec.DecodeInbound(packet, nr => nodes.FindByNumber(nr)?.Id, DataSource.Simulator, Link(s.Node));
        _queue.Writer.TryWrite(env);
    }

    /// <summary>Geschatte route en signaal op basis van afstand tot het coördinatiepunt op de kaart.</summary>
    private LinkInfo Link(Node n)
    {
        var dist = Math.Sqrt(Math.Pow(n.X - 46, 2) + Math.Pow(n.Y - 49, 2));
        var route = new List<string> { n.Id };
        if (dist > 18)
        {
            var hop = nodes.All().Where(o => o.Id != n.Id)
                .Select(o => (o, d: Math.Sqrt(Math.Pow(o.X - 46, 2) + Math.Pow(o.Y - 49, 2)), dn: Math.Sqrt(Math.Pow(o.X - n.X, 2) + Math.Pow(o.Y - n.Y, 2))))
                .Where(x => x.d < dist && x.dn < 25 && !options.OfflineNodes.Contains(x.o.Id)).OrderBy(x => x.dn).FirstOrDefault().o;
            if (hop is not null) route.Add(hop.Id);
        }
        route.Add("Gateway");
        return new LinkInfo((int)(-72 - dist * 0.9 + _rnd.Next(-3, 4)), Math.Round(9 - dist * 0.15, 1), route.Count - 1, route);
    }

    private static int Millivolt(double percent) => (int)(3300 + Math.Clamp(percent, 0, 100) * 9); // 3,30–4,20 V
}
