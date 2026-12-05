using System.Buffers.Binary;
using _72hnopower.Domain;

namespace _72hnopower.Infrastructure.Decoders;

// Eén decoder per berichttype en versie. Nieuwe sensor op de paal = nieuwe decoder, kern blijft gelijk.

/// <summary>Heartbeat v1: [0] accu % | [1..2] mV | [3..4] drukteteller | [5..6] laatst getoond bericht-ID.</summary>
public sealed class HeartbeatV1Decoder : IPayloadDecoder
{
    public MessageType MessageType => MessageType.Heartbeat;
    public byte Version => 1;

    public static byte[] Encode(int batteryPercent, int millivolt, int crowd, int lastShownMessageId)
    {
        var p = new byte[7];
        p[0] = (byte)Math.Clamp(batteryPercent, 0, 100);
        BinaryPrimitives.WriteUInt16BigEndian(p.AsSpan(1), (ushort)millivolt);
        BinaryPrimitives.WriteUInt16BigEndian(p.AsSpan(3), (ushort)crowd);
        BinaryPrimitives.WriteUInt16BigEndian(p.AsSpan(5), (ushort)lastShownMessageId);
        return p;
    }

    public NodeEvent Decode(Envelope e)
    {
        if (e.Payload.Length != 7) throw new FormatException("Heartbeat v1 verwacht 7 bytes");
        var p = e.Payload.AsSpan();
        return new HeartbeatEvent(e.NodeId, e.Sequence, e.SentAt, e.Source,
            p[0], BinaryPrimitives.ReadUInt16BigEndian(p[1..]), BinaryPrimitives.ReadUInt16BigEndian(p[3..]),
            BinaryPrimitives.ReadUInt16BigEndian(p[5..]));
    }
}

/// <summary>Melding v1: [0] soort (vaste keuze, geen vrije tekst van inwoners) | [1] teller.</summary>
public sealed class AlertV1Decoder : IPayloadDecoder
{
    public MessageType MessageType => MessageType.Alert;
    public byte Version => 1;

    public static byte[] Encode(AlertKind kind, int count) => [(byte)kind, (byte)Math.Clamp(count, 1, 255)];

    public NodeEvent Decode(Envelope e)
    {
        if (e.Payload.Length != 2) throw new FormatException("Melding v1 verwacht 2 bytes");
        var kind = Enum.IsDefined(typeof(AlertKind), e.Payload[0]) ? (AlertKind)e.Payload[0] : AlertKind.Overig;
        return new AlertEvent(e.NodeId, e.Sequence, e.SentAt, e.Source, kind, e.Payload[1]);
    }
}

/// <summary>Ontvangstbevestiging v1: [0..1] bericht-ID | [2] 1 = getoond op het scherm.</summary>
public sealed class AckV1Decoder : IPayloadDecoder
{
    public MessageType MessageType => MessageType.Ack;
    public byte Version => 1;

    public static byte[] Encode(int messageId, bool shown)
    {
        var p = new byte[3];
        BinaryPrimitives.WriteUInt16BigEndian(p, (ushort)messageId);
        p[2] = shown ? (byte)1 : (byte)0;
        return p;
    }

    public NodeEvent Decode(Envelope e)
    {
        if (e.Payload.Length != 3) throw new FormatException("Bevestiging v1 verwacht 3 bytes");
        return new AckEvent(e.NodeId, e.Sequence, e.SentAt, e.Source,
            BinaryPrimitives.ReadUInt16BigEndian(e.Payload), e.Payload[2] == 1);
    }
}
