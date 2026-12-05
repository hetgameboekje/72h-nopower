using _72hnopower.Application;
using _72hnopower.Domain;
using _72hnopower.Infrastructure.Persistence;
using _72hnopower.Infrastructure.Simulator;

namespace _72hnopower.Infrastructure;

/// <summary>
/// Start bij het opstarten: journaal afspelen, eventueel simulator vullen,
/// daarna alle ingest-adapters tegelijk uitlezen en door de verwerkingsketen sturen.
/// </summary>
public sealed class IngestWorker(
    IEnumerable<IIngestAdapter> adapters,
    IngestPipeline pipeline,
    JournalReplayer replayer,
    FileJournal journal,
    IStatusRepository status,
    RuntimeInfo runtime,
    IServiceProvider services,
    ILogger<IngestWorker> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct)
    {
        journal.Replaying = true;
        var replayed = await replayer.ReplayAsync();
        journal.Replaying = false;
        log.LogInformation("Journaal afgespeeld: {Count} regels", replayed);

        var firstSeen = status.All().Where(s => s.LastSeen is not null).Select(s => s.LastSeen!.Value).DefaultIfEmpty().Min();
        if (firstSeen != default) runtime.OutageStartedAt ??= firstSeen;

        if (services.GetService<LoraSimulator>() is { } sim)
        {
            sim.Initialise();
            if (status.All().All(s => s.LastSeen is null)) runtime.OutageStartedAt ??= sim.SeedHistory();
        }

        var tasks = adapters.Select(a => RunAdapterAsync(a, ct)).ToList();
        await Task.WhenAll(tasks);
    }

    private async Task RunAdapterAsync(IIngestAdapter adapter, CancellationToken ct)
    {
        log.LogInformation("Ingest-adapter gestart: {Name}", adapter.Name);
        try
        {
            await foreach (var e in adapter.ReadAsync(ct))
            {
                var r = await pipeline.ProcessAsync(e);
                if (!r.Accepted && r != IngestResult.Duplicate)
                    log.LogWarning("{Adapter}: pakket van {Node} geweigerd: {Reason}", adapter.Name, e.NodeId, r.Reason);
            }
        }
        catch (OperationCanceledException) { }
        catch (Exception ex) { log.LogError(ex, "Ingest-adapter {Name} gestopt", adapter.Name); }
    }
}
