namespace _72hnopower.Domain;

// De domeinlaag kent alleen deze abstracties (Dependency Inversion).
// Hardware, radio en opslag worden in Infrastructure ingevuld.

/// <summary>Bron van envelopes: LoRa-gateway, GET-bundel, IP-sync of simulator.</summary>
public interface IIngestAdapter
{
    string Name { get; }
    IAsyncEnumerable<Envelope> ReadAsync(CancellationToken ct);
}

/// <summary>Zet de payload van één berichttype en versie om naar een gebeurtenis.</summary>
public interface IPayloadDecoder
{
    MessageType MessageType { get; }
    byte Version { get; }
    NodeEvent Decode(Envelope envelope);
}

/// <summary>Kanaal waarlangs een bericht naar de palen gaat (LoRa, SET-bundel, IP).</summary>
public interface IOutboundChannel
{
    string Name { get; }
    Task SendAsync(OutboundMessage message, IReadOnlyList<string> nodeIds, CancellationToken ct);
}

public interface ISignatureService
{
    bool Verify(Envelope envelope);
    byte[] SignOutbound(ReadOnlySpan<byte> data);
}

public interface INodeRepository
{
    IReadOnlyList<Node> All();
    Node? Find(string nodeId);
    Node? FindByNumber(byte number);
}

public interface IStatusRepository
{
    NodeStatus Get(string nodeId);
    IReadOnlyList<NodeStatus> All();
    void AddSample(string nodeId, HeartbeatSample sample);
    IReadOnlyList<HeartbeatSample> Samples(string nodeId);
}

public interface IAlertRepository
{
    Alert? Find(int id);
    Alert? FindOpen(string nodeId, AlertKind kind);
    IReadOnlyList<Alert> All();
    Alert Add(string nodeId, AlertKind kind, DateTimeOffset at, DataSource source, LinkInfo? link);
}

public interface IMessageRepository
{
    OutboundMessage Add(byte templateId, string? freeText, IReadOnlyList<string> targets, string targetLabel,
        DateTimeOffset at, string sentBy);
    OutboundMessage? Find(int id);
    IReadOnlyList<OutboundMessage> All();
}

public interface ITemplateRepository
{
    IReadOnlyList<Template> All();
    Template? Find(byte id);
}

public interface IAuditLog
{
    void Write(string actor, string action, string details);
    IReadOnlyList<AuditEntry> All();
}

/// <summary>Append-only journaal: na een herstart wordt alles opnieuw afgespeeld (NFR04).</summary>
public interface IJournal
{
    void Append(string kind, object record);
    IEnumerable<(string Kind, string Json)> ReadAll();
}

/// <summary>Live melding naar alle open dashboards (SignalR).</summary>
public interface IDashboardNotifier
{
    Task ChangedAsync(string what, string? nodeId = null);
}

public interface IClock
{
    DateTimeOffset Now { get; }
}
