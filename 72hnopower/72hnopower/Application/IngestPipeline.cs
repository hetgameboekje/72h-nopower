using _72hnopower.Domain;

namespace _72hnopower.Application;

public sealed record IngestResult(bool Accepted, string Reason)
{
    public static readonly IngestResult Ok = new(true, "opgeslagen");
    public static readonly IngestResult Duplicate = new(false, "dubbel (al ontvangen)");
}

/// <summary>
/// Vaste verwerkingsketen voor elke envelope, ongeacht de route:
/// decoderen → handtekening controleren → ontdubbelen → opslaan (alleen toevoegen) → status bijwerken → melden.
/// </summary>
public sealed class IngestPipeline(
    INodeRepository nodes,
    IEnumerable<IPayloadDecoder> decoders,
    ISignatureService signatures,
    IStatusRepository status,
    IAlertRepository alerts,
    IMessageRepository messages,
    IJournal journal,
    IAuditLog audit,
    IDashboardNotifier notifier)
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private readonly List<IPayloadDecoder> _decoders = decoders.ToList();

    public DateTimeOffset? LastPacketAt { get; private set; }
    public int Rejected { get; private set; }
    public int Duplicates { get; private set; }

    public async Task<IngestResult> ProcessAsync(Envelope e, bool replay = false)
    {
        await _gate.WaitAsync();
        try
        {
            var result = Process(e, replay);
            if (!replay) LastPacketAt = DateTimeOffset.Now;
            if (result.Accepted && !replay) await notifier.ChangedAsync(e.Type.ToString().ToLowerInvariant(), e.NodeId);
            return result;
        }
        finally { _gate.Release(); }
    }

    private IngestResult Process(Envelope e, bool replay)
    {
        var node = nodes.Find(e.NodeId);
        if (node is null) return Reject(e, replay, "onbekende paal-ID");

        var decoder = _decoders.FirstOrDefault(d => d.MessageType == e.Type && d.Version == e.ProtocolVersion);
        if (decoder is null) return Reject(e, replay, $"geen decoder voor {e.Type} v{e.ProtocolVersion}");

        // UC07: ongeldige handtekening wordt niet opgeslagen, wel gelogd als beveiligingsgebeurtenis.
        if (!signatures.Verify(e)) return Reject(e, replay, "ongeldige handtekening");

        var s = status.Get(node.Id);
        if (s.SeenSequences.Contains(e.Sequence)) { Duplicates++; return IngestResult.Duplicate; } // F05

        NodeEvent ev;
        try { ev = decoder.Decode(e); }
        catch (FormatException ex) { return Reject(e, replay, ex.Message); }

        journal.Append("envelope", e);
        s.SeenSequences.Add(e.Sequence);
        s.HighestSequence = Math.Max(s.HighestSequence, e.Sequence);
        var newest = s.LastSeen is null || e.SentAt >= s.LastSeen;
        if (newest)
        {
            s.LastSeen = e.SentAt;
            s.LastSource = e.Source;
            if (e.Link is not null) s.LastLink = e.Link;
        }

        switch (ev)
        {
            case HeartbeatEvent hb:
                status.AddSample(node.Id, new HeartbeatSample(hb.SentAt, hb.BatteryPercent, hb.BatteryMillivolt, hb.CrowdCount));
                if (newest)
                {
                    s.BatteryPercent = hb.BatteryPercent;
                    s.BatteryMillivolt = hb.BatteryMillivolt;
                    s.CrowdCount = hb.CrowdCount;
                    s.LastShownMessageId = Math.Max(s.LastShownMessageId, hb.LastShownMessageId);
                }
                break;

            case AlertEvent al:
                var route = e.Link?.Route is { Count: > 0 } r ? " via " + string.Join(" → ", r) : "";
                var open = alerts.FindOpen(node.Id, al.Kind);
                if (open is not null && al.Count > open.Count)
                {
                    open.Count = al.Count;
                    open.Log.Add(new LogLine(al.SentAt, $"Teller verhoogd naar {al.Count}"));
                }
                else if (open is null)
                {
                    var a = alerts.Add(node.Id, al.Kind, al.SentAt, e.Source, e.Link);
                    a.Count = al.Count;
                    a.Log.Add(new LogLine(al.SentAt, "Melding ontvangen" + route));
                }
                break;

            case AckEvent ack:
                var m = messages.Find(ack.MessageId);
                if (m is not null && !m.Acks.ContainsKey(node.Id)) m.Acks[node.Id] = ack.SentAt;
                if (ack.Shown) s.LastShownMessageId = Math.Max(s.LastShownMessageId, ack.MessageId);
                break;
        }
        return IngestResult.Ok;
    }

    private IngestResult Reject(Envelope e, bool replay, string reason)
    {
        Rejected++;
        if (!replay) audit.Write("systeem", "beveiliging", $"Pakket geweigerd ({reason}) · paal {e.NodeId} · volgnr {e.Sequence} · bron {e.Source}");
        return new IngestResult(false, reason);
    }

    /// <summary>F06: ontbrekende volgnummers tussen het eerste en laatste ontvangen pakket.</summary>
    public static IReadOnlyList<uint> Gaps(NodeStatus s, int max = 50)
    {
        if (s.SeenSequences.Count == 0) return [];
        var gaps = new List<uint>();
        for (var i = s.SeenSequences.Min; i < s.SeenSequences.Max && gaps.Count < max; i++)
            if (!s.SeenSequences.Contains(i)) gaps.Add(i);
        return gaps;
    }
}
