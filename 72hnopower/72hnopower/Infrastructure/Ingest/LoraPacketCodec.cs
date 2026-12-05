using System.Buffers.Binary;
using System.Text;
using _72hnopower.Domain;

namespace _72hnopower.Infrastructure.Ingest;

/// <summary>
/// Binair pakketformaat over LoRa (protocolversie 1). Klein gehouden voor de zendtijd.
///
/// Paal → coördinatiepunt:
///   [0] versie | [1] paalnummer | [2..5] volgnummer (uint32) | [6..9] unix-tijd (uint32)
///   [10] berichttype | [11] lengte payload | payload | 8 bytes handtekening (HMAC-SHA256, ingekort)
///
/// Coördinatiepunt → palen:
///   [0] versie | [1] 0 | [2..3] bericht-ID | [4..7] unix-tijd | [8] sjabloon-ID
///   [9] aantal ontvangers (0 = alle) | paalnummers | [n] lengte vrije tekst | UTF-8 tekst | 8 bytes handtekening
/// </summary>
public static class LoraPacketCodec
{
    public const byte Version = 1;
    public const int HeaderLength = 12;
    public const int SignatureLength = 8;

    public static byte[] EncodeInbound(byte nodeNumber, uint seq, DateTimeOffset sentAt, MessageType type,
        ReadOnlySpan<byte> payload, Func<byte[], byte[]> sign)
    {
        var body = new byte[HeaderLength + payload.Length];
        body[0] = Version;
        body[1] = nodeNumber;
        BinaryPrimitives.WriteUInt32BigEndian(body.AsSpan(2), seq);
        BinaryPrimitives.WriteUInt32BigEndian(body.AsSpan(6), (uint)sentAt.ToUnixTimeSeconds());
        body[10] = (byte)type;
        body[11] = (byte)payload.Length;
        payload.CopyTo(body.AsSpan(HeaderLength));
        var sig = sign(body);
        return [.. body, .. sig.AsSpan(0, SignatureLength)];
    }

    /// <summary>Leest een ruw pakket. Gooit FormatException bij een kapot pakket.</summary>
    public static Envelope DecodeInbound(ReadOnlySpan<byte> packet, Func<byte, string?> nodeIdByNumber,
        DataSource source, LinkInfo? link = null)
    {
        if (packet.Length < HeaderLength + SignatureLength) throw new FormatException("Pakket te kort");
        if (packet[0] != Version) throw new FormatException($"Onbekende protocolversie {packet[0]}");
        var len = packet[11];
        if (packet.Length != HeaderLength + len + SignatureLength) throw new FormatException("Lengte klopt niet");

        var nodeId = nodeIdByNumber(packet[1]) ?? $"#{packet[1]}";
        return new Envelope(
            packet[0],
            nodeId,
            BinaryPrimitives.ReadUInt32BigEndian(packet[2..]),
            DateTimeOffset.FromUnixTimeSeconds(BinaryPrimitives.ReadUInt32BigEndian(packet[6..])),
            (MessageType)packet[10],
            packet.Slice(HeaderLength, len).ToArray(),
            packet.Slice(HeaderLength + len, SignatureLength).ToArray(),
            source,
            link);
    }

    /// <summary>De bytes waarover de handtekening is gezet, opnieuw opgebouwd uit de envelope.</summary>
    public static byte[] SignedPart(Envelope e, byte nodeNumber)
    {
        var body = new byte[HeaderLength + e.Payload.Length];
        body[0] = e.ProtocolVersion;
        body[1] = nodeNumber;
        BinaryPrimitives.WriteUInt32BigEndian(body.AsSpan(2), e.Sequence);
        BinaryPrimitives.WriteUInt32BigEndian(body.AsSpan(6), (uint)e.SentAt.ToUnixTimeSeconds());
        body[10] = (byte)e.Type;
        body[11] = (byte)e.Payload.Length;
        e.Payload.CopyTo(body.AsSpan(HeaderLength));
        return body;
    }

    public static byte[] EncodeOutbound(OutboundMessage m, IReadOnlyList<byte> targetNumbers, bool allNodes,
        Func<byte[], byte[]> sign)
    {
        var text = m.FreeText is null ? [] : Encoding.UTF8.GetBytes(m.FreeText);
        if (text.Length > 180) throw new ArgumentException("Vrije tekst max. 180 bytes");
        var targets = allNodes ? [] : targetNumbers;
        var body = new List<byte> { Version, 0 };
        var tmp = new byte[4];
        BinaryPrimitives.WriteUInt16BigEndian(tmp, (ushort)m.Id);
        body.AddRange(tmp[..2]);
        BinaryPrimitives.WriteUInt32BigEndian(tmp, (uint)m.SentAt.ToUnixTimeSeconds());
        body.AddRange(tmp);
        body.Add(m.TemplateId);
        body.Add((byte)targets.Count);
        body.AddRange(targets);
        body.Add((byte)text.Length);
        body.AddRange(text);
        var bytes = body.ToArray();
        return [.. bytes, .. sign(bytes).AsSpan(0, SignatureLength)];
    }

    public static int EstimateOutboundSize(int targetCount, int freeTextBytes)
        => 10 + targetCount + 1 + freeTextBytes + SignatureLength;
}
