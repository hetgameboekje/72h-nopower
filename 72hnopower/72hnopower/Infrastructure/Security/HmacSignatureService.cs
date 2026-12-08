using System.Security.Cryptography;
using System.Text;
using _72hnopower.Domain;
using _72hnopower.Infrastructure.Ingest;

namespace _72hnopower.Infrastructure.Security;

public sealed class SecurityOptions
{
    /// <summary>
    /// Alleen voor de demo: sleutels per paal worden hieruit afgeleid.
    /// In het echt krijgt elke paal een eigen sleutel via een SET-pakket (open vraag Alexander: Ed25519 of HMAC).
    /// </summary>
    public string DemoMasterKey { get; set; } = "";
}

/// <summary>Ingekorte HMAC-SHA256 (8 bytes) per paal en per coördinatiepunt (NFR09).</summary>
public sealed class HmacSignatureService(SecurityOptions options, INodeRepository nodes) : ISignatureService
{
    private readonly byte[] _master = Encoding.UTF8.GetBytes(
        string.IsNullOrWhiteSpace(options.DemoMasterKey) ? throw new InvalidOperationException("Security:DemoMasterKey ontbreekt") : options.DemoMasterKey);

    public byte[] KeyFor(string id) => HMACSHA256.HashData(_master, Encoding.UTF8.GetBytes("node:" + id));

    public byte[] SignForNode(string nodeId, byte[] data) => HMACSHA256.HashData(KeyFor(nodeId), data);

    public bool Verify(Envelope e)
    {
        var node = nodes.Find(e.NodeId);
        if (node is null || e.Signature.Length != LoraPacketCodec.SignatureLength) return false;
        var expected = SignForNode(node.Id, LoraPacketCodec.SignedPart(e, node.Number)).AsSpan(0, LoraPacketCodec.SignatureLength);
        return CryptographicOperations.FixedTimeEquals(expected, e.Signature);
    }

    public byte[] SignOutbound(ReadOnlySpan<byte> data) => HMACSHA256.HashData(KeyFor("coordinator"), data.ToArray());
}
