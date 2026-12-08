using System.Collections.Concurrent;
using System.Threading.Channels;
using _72hnopower.Domain;

namespace _72hnopower.Infrastructure.Ingest;

/// <summary>
/// Ontvangst via de Meshtastic-bridge (tools/meshtastic_bridge.py).
/// De bridge leest de USB-module uit en post ruwe pakketten naar /api/ingest/lora.
/// Zo zit radiospecifieke code niet in de kern: bij MeshCore verandert alleen de bridge.
/// </summary>
public sealed class MeshtasticGatewayAdapter : IIngestAdapter
{
    private readonly Channel<Envelope> _queue = Channel.CreateUnbounded<Envelope>();
    public string Name => "Meshtastic-gateway (USB)";
    public DateTimeOffset? LastBridgeContact { get; private set; }

    public void Enqueue(Envelope e) { LastBridgeContact = DateTimeOffset.Now; _queue.Writer.TryWrite(e); }
    public void Touch() => LastBridgeContact = DateTimeOffset.Now;

    public IAsyncEnumerable<Envelope> ReadAsync(CancellationToken ct) => _queue.Reader.ReadAllAsync(ct);
}

public sealed record OutboxPacket(int MessageId, string Base64, DateTimeOffset QueuedAt);

/// <summary>Uitgaand via Meshtastic: pakketten wachten in een outbox tot de bridge ze ophaalt en uitzendt.</summary>
public sealed class MeshtasticOutboxChannel(INodeRepository nodes, ISignatureService signer) : IOutboundChannel
{
    private readonly ConcurrentQueue<OutboxPacket> _outbox = new();
    public string Name => "Meshtastic (USB-bridge)";

    public Task SendAsync(OutboundMessage message, IReadOnlyList<string> nodeIds, CancellationToken ct)
    {
        var all = nodeIds.Count == nodes.All().Count;
        var numbers = nodeIds.Select(id => nodes.Find(id)!.Number).ToList();
        var packet = LoraPacketCodec.EncodeOutbound(message, numbers, all, b => signer.SignOutbound(b));
        _outbox.Enqueue(new OutboxPacket(message.Id, Convert.ToBase64String(packet), DateTimeOffset.Now));
        return Task.CompletedTask;
    }

    public IReadOnlyList<OutboxPacket> Drain()
    {
        var list = new List<OutboxPacket>();
        while (_outbox.TryDequeue(out var p)) list.Add(p);
        return list;
    }
}
