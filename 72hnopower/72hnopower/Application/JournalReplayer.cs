using System.Text.Json;
using _72hnopower.Domain;

namespace _72hnopower.Application;

/// <summary>Bouwt na een herstart de toestand opnieuw op uit het journaal (NFR04).</summary>
public sealed class JournalReplayer(IJournal journal, IngestPipeline pipeline, IMessageRepository messages,
    IAlertRepository alerts, Action<AuditEntry> restoreAudit)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    public async Task<int> ReplayAsync()
    {
        var count = 0;
        foreach (var (kind, json) in journal.ReadAll().ToList())
        {
            switch (kind)
            {
                case "envelope":
                    var e = JsonSerializer.Deserialize<Envelope>(json, Json);
                    if (e is not null) await pipeline.ProcessAsync(e, replay: true);
                    break;
                case "message":
                    var m = JsonSerializer.Deserialize<MessageRecord>(json, Json)!;
                    messages.Add(m.TemplateId, m.FreeText, m.Targets, m.TargetLabel, m.SentAt, m.SentBy);
                    break;
                case "alert":
                    var r = JsonSerializer.Deserialize<AlertActionRecord>(json, Json)!;
                    if (alerts.Find(r.AlertId) is { } a) { try { AlertService.Apply(a, r); } catch (DomainException) { } }
                    break;
                case "audit":
                    restoreAudit(JsonSerializer.Deserialize<AuditEntry>(json, Json)!);
                    break;
            }
            count++;
        }
        return count;
    }
}
