using _72hnopower.Domain;

namespace _72hnopower.Application;

public sealed class DomainException(string message) : Exception(message);

public sealed record SendMessageCommand(byte TemplateId, string? FreeText, string Mode, string[]? Areas, string[]? NodeIds);

/// <summary>UC01: bericht uit een sjabloon naar alle palen, een gebied of specifieke palen (F12).</summary>
public sealed class MessageService(
    ITemplateRepository templates,
    INodeRepository nodes,
    IMessageRepository messages,
    IOutboundChannel channel,
    IJournal journal,
    IAuditLog audit,
    IClock clock,
    IDashboardNotifier notifier)
{
    public async Task<OutboundMessage> SendAsync(SendMessageCommand cmd, string actor, Role role, CancellationToken ct)
    {
        var tpl = templates.Find(cmd.TemplateId) ?? throw new DomainException("Onbekend sjabloon");
        string? text = null;
        if (tpl.FreeText)
        {
            if (role != Role.Coordinator) throw new DomainException("Een vrij bericht mag alleen de rol coördinator versturen.");
            text = cmd.FreeText?.Trim();
            if (string.IsNullOrEmpty(text)) throw new DomainException("Vrij bericht is leeg.");
            if (System.Text.Encoding.UTF8.GetByteCount(text) > 180) throw new DomainException("Vrij bericht is langer dan 180 bytes.");
        }

        var (targets, label) = ResolveTargets(cmd);
        if (targets.Count == 0) throw new DomainException("Kies minstens één paal of gebied.");

        var m = messages.Add(tpl.Id, text, targets, label, clock.Now, actor);
        journal.Append("message", new MessageRecord(m.Id, m.TemplateId, m.FreeText, m.Targets.ToArray(), m.TargetLabel, m.SentAt, m.SentBy));
        audit.Write(actor, "bericht verstuurd", $"#{m.Id:0000} {tpl.Label} → {label} ({targets.Count} palen) via {channel.Name}");
        await channel.SendAsync(m, targets, ct);
        await notifier.ChangedAsync("message");
        return m;
    }

    private (List<string> Targets, string Label) ResolveTargets(SendMessageCommand cmd)
    {
        var all = nodes.All();
        return cmd.Mode switch
        {
            "alle" => (all.Select(n => n.Id).ToList(), "Alle palen"),
            "gebied" => (all.Where(n => cmd.Areas?.Contains(n.Area) == true).Select(n => n.Id).ToList(),
                         string.Join(", ", cmd.Areas ?? [])),
            "paal" => (all.Where(n => cmd.NodeIds?.Contains(n.Id, StringComparer.OrdinalIgnoreCase) == true).Select(n => n.Id).ToList(),
                       string.Join(", ", cmd.NodeIds ?? [])),
            _ => throw new DomainException("Onbekende ontvangerskeuze")
        };
    }
}

public sealed record MessageRecord(int Id, byte TemplateId, string? FreeText, string[] Targets, string TargetLabel, DateTimeOffset SentAt, string SentBy);
public sealed record AlertActionRecord(int AlertId, string Action, string Actor, DateTimeOffset At);

/// <summary>UC04: melding oppakken en afhandelen, met audit log (F11, F19).</summary>
public sealed class AlertService(IAlertRepository alerts, IJournal journal, IAuditLog audit, IClock clock, IDashboardNotifier notifier)
{
    public async Task<Alert> ApplyAsync(int alertId, string action, string actor)
    {
        var a = alerts.Find(alertId) ?? throw new DomainException("Melding niet gevonden");
        var rec = new AlertActionRecord(alertId, action, actor, clock.Now);
        Apply(a, rec);
        journal.Append("alert", rec);
        audit.Write(actor, "melding " + action, $"Melding {a.Id} ({a.Kind}) bij {a.NodeId}");
        await notifier.ChangedAsync("alert", a.NodeId);
        return a;
    }

    public static void Apply(Alert a, AlertActionRecord r)
    {
        switch (r.Action)
        {
            case "oppakken":
                if (a.Status == AlertStatus.Afgehandeld) throw new DomainException("Melding is al afgehandeld");
                a.Status = AlertStatus.Opgepakt; a.PickedUpBy = r.Actor;
                a.Log.Add(new LogLine(r.At, $"Opgepakt door {r.Actor}")); break;
            case "afhandelen":
                a.Status = AlertStatus.Afgehandeld;
                a.Log.Add(new LogLine(r.At, $"Afgehandeld door {r.Actor}")); break;
            case "doorzetten":
                a.Log.Add(new LogLine(r.At, $"Doorgezet naar hulpdienst door {r.Actor}")); break;
            default: throw new DomainException("Onbekende actie");
        }
    }
}
