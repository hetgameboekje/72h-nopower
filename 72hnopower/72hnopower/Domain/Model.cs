namespace _72hnopower.Domain;

/// <summary>Route waarlangs data binnenkwam (F07: bron altijd zichtbaar).</summary>
public enum DataSource { LoRa, Bundle, Ip, Simulator }

/// <summary>Soort bericht in een envelope. Byte-waarde staat ook zo in het LoRa-pakket.</summary>
public enum MessageType : byte { Heartbeat = 1, Alert = 2, Ack = 3 }

/// <summary>Stoplichtmethode voor de leeftijd van data (README).</summary>
public enum DataAge { Groen, Oranje, Rood, Zwart }

public enum NodeHealth { Online, AccuLaag, GeenContact, Onbekend }

public enum AlertStatus { Nieuw, Opgepakt, Afgehandeld }

public enum AlertKind : byte { MedischeHulp = 1, Drinkwater = 2, Vervoer = 3, Voedsel = 4, Overig = 9 }

public enum Role { Operator, Coordinator, Beheerder }

/// <summary>Een informatiepunt (paal). Vaste gegevens uit configuratie.</summary>
public sealed record Node(string Id, byte Number, string Name, string Area, double X, double Y);

/// <summary>
/// Vast contract voor elk binnenkomend bericht, ongeacht de route (LoRa, bundel, IP).
/// Byte 0 van het pakket is de protocolversie.
/// </summary>
public sealed record Envelope(
    byte ProtocolVersion,
    string NodeId,
    uint Sequence,
    DateTimeOffset SentAt,
    MessageType Type,
    byte[] Payload,
    byte[] Signature,
    DataSource Source,
    LinkInfo? Link = null);

/// <summary>Radio-informatie die de gateway meegeeft (alleen bij LoRa).</summary>
public sealed record LinkInfo(int? Rssi, double? Snr, int? Hops, IReadOnlyList<string> Route);

/// <summary>Gedecodeerde gebeurtenis van een paal.</summary>
public abstract record NodeEvent(string NodeId, uint Sequence, DateTimeOffset SentAt, DataSource Source);

public sealed record HeartbeatEvent(string NodeId, uint Sequence, DateTimeOffset SentAt, DataSource Source,
    int BatteryPercent, int BatteryMillivolt, int CrowdCount, int LastShownMessageId)
    : NodeEvent(NodeId, Sequence, SentAt, Source);

public sealed record AlertEvent(string NodeId, uint Sequence, DateTimeOffset SentAt, DataSource Source,
    AlertKind Kind, int Count)
    : NodeEvent(NodeId, Sequence, SentAt, Source);

public sealed record AckEvent(string NodeId, uint Sequence, DateTimeOffset SentAt, DataSource Source,
    int MessageId, bool Shown)
    : NodeEvent(NodeId, Sequence, SentAt, Source);

/// <summary>Opgeslagen meetpunt voor grafieken (accu, drukte).</summary>
public sealed record HeartbeatSample(DateTimeOffset At, int BatteryPercent, int BatteryMillivolt, int CrowdCount);

/// <summary>Actuele status van een paal, afgeleid uit de laatste gebeurtenissen (F07).</summary>
public sealed class NodeStatus
{
    public required string NodeId { get; init; }
    public int? BatteryPercent { get; set; }
    public int? BatteryMillivolt { get; set; }
    public int CrowdCount { get; set; }
    public int LastShownMessageId { get; set; }
    public DateTimeOffset? LastSeen { get; set; }
    public DataSource? LastSource { get; set; }
    public LinkInfo? LastLink { get; set; }
    public uint HighestSequence { get; set; }
    public SortedSet<uint> SeenSequences { get; } = new();
}

public sealed class Alert
{
    public required int Id { get; init; }
    public required string NodeId { get; init; }
    public required AlertKind Kind { get; init; }
    public required DateTimeOffset ReceivedAt { get; init; }
    public required DataSource Source { get; init; }
    public LinkInfo? Link { get; init; }
    public int Count { get; set; } = 1;
    public AlertStatus Status { get; set; } = AlertStatus.Nieuw;
    public string? PickedUpBy { get; set; }
    public List<LogLine> Log { get; } = new();
}

public sealed record LogLine(DateTimeOffset At, string Text);

/// <summary>Vast bericht met vertalingen (F17).</summary>
public sealed record Template(byte Id, string Label, string Title, string Text, string Icon,
    IReadOnlyDictionary<string, string> Translations, bool FreeText = false);

public sealed class OutboundMessage
{
    public required int Id { get; init; }
    public required byte TemplateId { get; init; }
    public string? FreeText { get; init; }
    public required IReadOnlyList<string> Targets { get; init; }
    public required string TargetLabel { get; init; }
    public required DateTimeOffset SentAt { get; init; }
    public required string SentBy { get; init; }
    public Dictionary<string, DateTimeOffset> Acks { get; } = new();
}

public sealed record AuditEntry(DateTimeOffset At, string Actor, string Action, string Details);
