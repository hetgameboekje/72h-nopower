using _72hnopower.Domain;

namespace _72hnopower.Infrastructure.Persistence;

// Repositories zonder Entity Framework. De data leeft in het geheugen en wordt bij het
// opstarten opnieuw opgebouwd uit het append-only journaal (FileJournal).
// Een SQLite-implementatie kan later dezelfde interfaces invullen zonder de kern te raken.

public sealed class NodeConfig
{
    public string Id { get; set; } = "";
    public byte Number { get; set; }
    public string Name { get; set; } = "";
    public string Area { get; set; } = "";
    public double X { get; set; }
    public double Y { get; set; }
}

public sealed class ConfigNodeRepository : INodeRepository
{
    private readonly List<Node> _nodes;

    public ConfigNodeRepository(IEnumerable<NodeConfig> config)
    {
        _nodes = config.Select(c => new Node(c.Id, c.Number, c.Name, c.Area, c.X, c.Y)).ToList();
        if (_nodes.Select(n => n.Number).Distinct().Count() != _nodes.Count)
            throw new InvalidOperationException("Paalnummers in Nodes moeten uniek zijn");
    }

    public IReadOnlyList<Node> All() => _nodes;
    public Node? Find(string nodeId) => _nodes.FirstOrDefault(n => n.Id.Equals(nodeId, StringComparison.OrdinalIgnoreCase));
    public Node? FindByNumber(byte number) => _nodes.FirstOrDefault(n => n.Number == number);
}

public sealed class InMemoryStatusRepository : IStatusRepository
{
    private readonly Dictionary<string, NodeStatus> _status = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, List<HeartbeatSample>> _samples = new(StringComparer.OrdinalIgnoreCase);
    private readonly Lock _lock = new();

    public NodeStatus Get(string nodeId)
    {
        lock (_lock)
        {
            if (!_status.TryGetValue(nodeId, out var s)) _status[nodeId] = s = new NodeStatus { NodeId = nodeId };
            return s;
        }
    }

    public IReadOnlyList<NodeStatus> All() { lock (_lock) return _status.Values.ToList(); }

    public void AddSample(string nodeId, HeartbeatSample sample)
    {
        lock (_lock)
        {
            if (!_samples.TryGetValue(nodeId, out var list)) _samples[nodeId] = list = new();
            list.Add(sample);
            list.Sort((a, b) => a.At.CompareTo(b.At));
            if (list.Count > 500) list.RemoveRange(0, list.Count - 500);
        }
    }

    public IReadOnlyList<HeartbeatSample> Samples(string nodeId)
    {
        lock (_lock) return _samples.TryGetValue(nodeId, out var l) ? l.ToList() : [];
    }
}

public sealed class InMemoryAlertRepository : IAlertRepository
{
    private readonly List<Alert> _alerts = new();
    private readonly Lock _lock = new();

    public Alert? Find(int id) { lock (_lock) return _alerts.FirstOrDefault(a => a.Id == id); }

    public Alert? FindOpen(string nodeId, AlertKind kind)
    {
        lock (_lock)
            return _alerts.LastOrDefault(a => a.NodeId == nodeId && a.Kind == kind && a.Status != AlertStatus.Afgehandeld);
    }

    public IReadOnlyList<Alert> All() { lock (_lock) return _alerts.ToList(); }

    public Alert Add(string nodeId, AlertKind kind, DateTimeOffset at, DataSource source, LinkInfo? link)
    {
        lock (_lock)
        {
            var a = new Alert { Id = _alerts.Count + 1, NodeId = nodeId, Kind = kind, ReceivedAt = at, Source = source, Link = link };
            _alerts.Add(a);
            return a;
        }
    }
}

public sealed class InMemoryMessageRepository : IMessageRepository
{
    private readonly List<OutboundMessage> _messages = new();
    private readonly Lock _lock = new();

    public OutboundMessage Add(byte templateId, string? freeText, IReadOnlyList<string> targets, string targetLabel,
        DateTimeOffset at, string sentBy)
    {
        lock (_lock)
        {
            var m = new OutboundMessage
            {
                Id = _messages.Count + 1, TemplateId = templateId, FreeText = freeText, Targets = targets,
                TargetLabel = targetLabel, SentAt = at, SentBy = sentBy
            };
            _messages.Add(m);
            return m;
        }
    }

    public OutboundMessage? Find(int id) { lock (_lock) return _messages.FirstOrDefault(m => m.Id == id); }
    public IReadOnlyList<OutboundMessage> All() { lock (_lock) return _messages.ToList(); }
}

public sealed class InMemoryAuditLog(IJournal journal, IClock clock) : IAuditLog
{
    private readonly List<AuditEntry> _entries = new();
    private readonly Lock _lock = new();

    public void Write(string actor, string action, string details)
    {
        var e = new AuditEntry(clock.Now, actor, action, details);
        lock (_lock) _entries.Add(e);
        journal.Append("audit", e);
    }

    /// <summary>Alleen voor het afspelen van het journaal: niet opnieuw wegschrijven.</summary>
    internal void Restore(AuditEntry e) { lock (_lock) _entries.Add(e); }

    public IReadOnlyList<AuditEntry> All() { lock (_lock) return _entries.ToList(); }
}

/// <summary>Vaste berichten met vertalingen (F17). Teksten uit de mockup; [PLAATS] = invulveld.</summary>
public sealed class StaticTemplateRepository : ITemplateRepository
{
    private static readonly List<Template> Templates =
    [
        new(1, "Noodsteunpunt open", "NOODSTEUNPUNT OPEN", "Noodsteunpunt open in uw wijk. Water, warmte en EHBO aanwezig.", "home",
            new Dictionary<string, string> { ["EN"] = "Emergency shelter open", ["AR"] = "مركز الطوارئ مفتوح", ["TR"] = "Acil durum merkezi açık", ["PL"] = "Punkt pomocy otwarty" }),
        new(2, "Drinkwater", "DRINKWATER", "Drinkwater verkrijgbaar bij het noodsteunpunt. Neem een eigen fles of jerrycan mee.", "water",
            new Dictionary<string, string> { ["EN"] = "Drinking water available", ["AR"] = "مياه الشرب متوفرة", ["TR"] = "İçme suyu mevcut", ["PL"] = "Woda pitna dostępna" }),
        new(3, "Blijf binnen", "BLIJF BINNEN", "Houd ramen en deuren dicht. Luister naar de noodzender op de radio.", "house",
            new Dictionary<string, string> { ["EN"] = "Stay inside", ["AR"] = "ابقَ في المنزل", ["TR"] = "Evde kalın", ["PL"] = "Zostań w domu" }),
        new(4, "Stroom terug verwacht", "STROOM TERUG VERWACHT", "De stroom komt naar verwachting binnen 12 uur terug. Houd deze paal in de gaten.", "bolt",
            new Dictionary<string, string> { ["EN"] = "Power expected back", ["AR"] = "عودة الكهرباء متوقعة", ["TR"] = "Elektrik bekleniyor", ["PL"] = "Prąd wkrótce wróci" }),
        new(5, "Stroomuitval bevestigd", "STROOMUITVAL", "Er is een grote stroomstoring. Deze paal geeft actuele informatie van de veiligheidsregio.", "alert",
            new Dictionary<string, string> { ["EN"] = "Power outage confirmed", ["AR"] = "انقطاع التيار مؤكد", ["TR"] = "Elektrik kesintisi", ["PL"] = "Awaria prądu" }),
        new(255, "Vrij bericht", "BERICHT", "", "text", new Dictionary<string, string>(), FreeText: true)
    ];

    public IReadOnlyList<Template> All() => Templates;
    public Template? Find(byte id) => Templates.FirstOrDefault(t => t.Id == id);
}

public sealed class SystemClock : IClock
{
    public DateTimeOffset Now => DateTimeOffset.Now;
}
