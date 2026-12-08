using System.Text;
using _72hnopower.Application;
using _72hnopower.Domain;
using Microsoft.AspNetCore.Mvc;

namespace _72hnopower.Presentation.Controllers;

[ApiController]
[Route("api")]
public sealed class DashboardController(
    DashboardQueries queries,
    MessageService messageService,
    AlertService alertService,
    IAuditLog audit) : ControllerBase
{
    // Demo-login: naam en rol komen uit de keuzelijst rechtsboven (X-Actor / X-Role).
    // Echte login (Keycloak/Authentik, NFR08) komt in de buitenste laag; de use cases veranderen daar niet door.
    private string Actor => Request.Headers.TryGetValue("X-Actor", out var a) && !string.IsNullOrWhiteSpace(a) ? a.ToString() : "operator";
    private Role Role => Enum.TryParse<Role>(Request.Headers["X-Role"].ToString(), true, out var r) ? r : Role.Operator;

    [HttpGet("overview")]
    public OverviewDto Overview() => queries.Overview();

    [HttpGet("messages")]
    public MessagesDto Messages() => queries.Messages();

    [HttpGet("nodes/{id}")]
    public ActionResult<NodeDetailDto> Node(string id) => queries.Detail(id) is { } d ? d : NotFound();

    [HttpPost("messages")]
    public async Task<IActionResult> Send([FromBody] SendMessageCommand cmd, CancellationToken ct)
    {
        try
        {
            var m = await messageService.SendAsync(cmd, Actor, Role, ct);
            return Ok(new { m.Id, targets = m.Targets.Count });
        }
        catch (DomainException ex) { return BadRequest(new { error = ex.Message }); }
    }

    [HttpPost("alerts/{id:int}/{action}")]
    public async Task<IActionResult> AlertAction(int id, string action)
    {
        try { await alertService.ApplyAsync(id, action, Actor); return Ok(); }
        catch (DomainException ex) { return BadRequest(new { error = ex.Message }); }
    }

    [HttpGet("audit")]
    public IEnumerable<AuditEntry> Audit() => audit.All().OrderByDescending(a => a.At).Take(200);

    /// <summary>F20: logboek als CSV voor evaluatie achteraf, zonder persoonsgegevens van inwoners.</summary>
    [HttpGet("export/audit.csv")]
    public FileContentResult ExportAudit()
    {
        var sb = new StringBuilder("tijd;actor;actie;details\n");
        foreach (var a in audit.All())
            sb.AppendLine($"{a.At:yyyy-MM-dd HH:mm:ss};{Csv(a.Actor)};{Csv(a.Action)};{Csv(a.Details)}");
        return File(Encoding.UTF8.GetPreamble().Concat(Encoding.UTF8.GetBytes(sb.ToString())).ToArray(), "text/csv", "lighthouse-auditlog.csv");
    }

    private static string Csv(string s) => s.Contains(';') || s.Contains('"') ? $"\"{s.Replace("\"", "\"\"")}\"" : s;
}
