using _72hnopower.Application;
using _72hnopower.Domain;
using _72hnopower.Infrastructure.Ingest;
using Microsoft.AspNetCore.Mvc;

namespace _72hnopower.Presentation.Controllers;

public sealed record LoraPacketDto(string Packet, int? Rssi, double? Snr, int? HopStart, int? HopLimit, string? Relay);

/// <summary>Ingang voor de Meshtastic-bridge en voor GET-bundels (F01, F02).</summary>
[ApiController]
[Route("api")]
public sealed class IngestController(
    MeshtasticGatewayAdapter gateway,
    MeshtasticOutboxChannel outbox,
    INodeRepository nodes,
    IngestPipeline pipeline) : ControllerBase
{
    /// <summary>De bridge post elk ontvangen Meshtastic-pakket (PRIVATE_APP-poort) als base64.</summary>
    [HttpPost("ingest/lora")]
    public IActionResult Lora([FromBody] LoraPacketDto dto)
    {
        Envelope e;
        try
        {
            var bytes = Convert.FromBase64String(dto.Packet);
            int? hops = dto.HopStart is { } hs && dto.HopLimit is { } hl ? hs - hl : null;
            var nodeNumber = bytes.Length > 1 ? bytes[1] : (byte)0;
            var route = new List<string> { nodes.FindByNumber(nodeNumber)?.Id ?? "?" };
            if (!string.IsNullOrEmpty(dto.Relay)) route.Add(dto.Relay);
            route.Add("Gateway");
            e = LoraPacketCodec.DecodeInbound(bytes, nr => nodes.FindByNumber(nr)?.Id, DataSource.LoRa,
                new LinkInfo(dto.Rssi, dto.Snr, hops, route));
        }
        catch (FormatException ex) { return BadRequest(new { error = ex.Message }); }
        gateway.Enqueue(e);
        return Accepted();
    }

    /// <summary>De bridge haalt hier berichten op die naar de palen moeten.</summary>
    [HttpGet("lora/outbox")]
    public IReadOnlyList<OutboxPacket> Outbox() { gateway.Touch(); return outbox.Drain(); }

    /// <summary>F02/UC05: GET-bundel (één base64-pakket per regel) van een vrijwilliger importeren.</summary>
    [HttpPost("ingest/bundle")]
    [RequestSizeLimit(5_000_000)]
    public async Task<IActionResult> Bundle(IFormFile file)
    {
        int ok = 0, dup = 0, bad = 0;
        using var reader = new StreamReader(file.OpenReadStream());
        while (await reader.ReadLineAsync() is { } line)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            try
            {
                var e = LoraPacketCodec.DecodeInbound(Convert.FromBase64String(line.Trim()), nr => nodes.FindByNumber(nr)?.Id, DataSource.Bundle);
                var r = await pipeline.ProcessAsync(e);
                if (r.Accepted) ok++; else if (r == IngestResult.Duplicate) dup++; else bad++;
            }
            catch (FormatException) { bad++; }
        }
        return Ok(new { opgeslagen = ok, dubbel = dup, geweigerd = bad });
    }
}
