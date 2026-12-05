using _72hnopower.Application;
using _72hnopower.Domain;
using _72hnopower.Infrastructure;
using _72hnopower.Infrastructure.Decoders;
using _72hnopower.Infrastructure.Ingest;
using _72hnopower.Infrastructure.Persistence;
using _72hnopower.Infrastructure.Security;
using _72hnopower.Infrastructure.Simulator;
using _72hnopower.Presentation.Hubs;

var builder = WebApplication.CreateBuilder(args);
var config = builder.Configuration;
var services = builder.Services;

// --- Configuratie (gebieden, drempels en palen staan in appsettings.json, niet in code) ---
var mode = config["Lora:Mode"] ?? "Simulator";
var simulator = mode.Equals("Simulator", StringComparison.OrdinalIgnoreCase);
var dashboardOptions = config.GetSection("Dashboard").Get<DashboardOptions>() ?? new();
var simulatorOptions = config.GetSection("Simulator").Get<SimulatorOptions>() ?? new();
if (simulator)
{
    // De simulator stuurt sneller heartbeats dan de echte palen (1× per uur).
    dashboardOptions.HeartbeatInterval = TimeSpan.FromSeconds(simulatorOptions.HeartbeatSeconds);
    dashboardOptions.AckTimeout = TimeSpan.FromMinutes(1);
}
services.AddSingleton(dashboardOptions);
services.AddSingleton(simulatorOptions);
services.AddSingleton(config.GetSection("Security").Get<SecurityOptions>() ?? new());
services.AddSingleton(new RuntimeInfo { Mode = simulator ? "Simulator" : "Meshtastic" });

// --- Infrastructure: opslag (zonder Entity Framework) ---
var journalPath = Path.Combine(builder.Environment.ContentRootPath, config["Storage:JournalPath"] ?? "data/journal.jsonl");
services.AddSingleton(new FileJournal(journalPath));
services.AddSingleton<IJournal>(sp => sp.GetRequiredService<FileJournal>());
services.AddSingleton<IClock, SystemClock>();
services.AddSingleton<INodeRepository>(new ConfigNodeRepository(config.GetSection("Nodes").Get<List<NodeConfig>>() ?? []));
services.AddSingleton<IStatusRepository, InMemoryStatusRepository>();
services.AddSingleton<IAlertRepository, InMemoryAlertRepository>();
services.AddSingleton<IMessageRepository, InMemoryMessageRepository>();
services.AddSingleton<ITemplateRepository, StaticTemplateRepository>();
services.AddSingleton<InMemoryAuditLog>();
services.AddSingleton<IAuditLog>(sp => sp.GetRequiredService<InMemoryAuditLog>());

// --- Infrastructure: beveiliging en decoders (nieuw berichttype = extra regel hier) ---
services.AddSingleton<HmacSignatureService>();
services.AddSingleton<ISignatureService>(sp => sp.GetRequiredService<HmacSignatureService>());
services.AddSingleton<IPayloadDecoder, HeartbeatV1Decoder>();
services.AddSingleton<IPayloadDecoder, AlertV1Decoder>();
services.AddSingleton<IPayloadDecoder, AckV1Decoder>();

// --- Infrastructure: ingest-adapters en uitgaand kanaal ---
services.AddSingleton<MeshtasticGatewayAdapter>();
services.AddSingleton<IIngestAdapter>(sp => sp.GetRequiredService<MeshtasticGatewayAdapter>());
services.AddSingleton<MeshtasticOutboxChannel>();
if (simulator)
{
    services.AddSingleton<LoraSimulator>();
    services.AddSingleton<IIngestAdapter>(sp => sp.GetRequiredService<LoraSimulator>());
    services.AddSingleton<IOutboundChannel>(sp => sp.GetRequiredService<LoraSimulator>());
}
else
{
    services.AddSingleton<IOutboundChannel>(sp => sp.GetRequiredService<MeshtasticOutboxChannel>());
}

// --- Application ---
services.AddSingleton<IDashboardNotifier, SignalRNotifier>();
services.AddSingleton<IngestPipeline>();
services.AddSingleton<MessageService>();
services.AddSingleton<AlertService>();
services.AddSingleton<DashboardQueries>();
services.AddSingleton(sp => new JournalReplayer(sp.GetRequiredService<IJournal>(), sp.GetRequiredService<IngestPipeline>(),
    sp.GetRequiredService<IMessageRepository>(), sp.GetRequiredService<IAlertRepository>(),
    e => sp.GetRequiredService<InMemoryAuditLog>().Restore(e)));
services.AddHostedService<IngestWorker>();

// --- Presentation ---
services.AddControllers().AddJsonOptions(o =>
    o.JsonSerializerOptions.Converters.Add(new System.Text.Json.Serialization.JsonStringEnumConverter()));
services.AddSignalR();
services.AddOpenApi();

var app = builder.Build();

if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
}

app.UseDefaultFiles();
app.UseStaticFiles();
app.MapControllers();
app.MapHub<DashboardHub>("/hubs/dashboard");

app.Logger.LogInformation("Digital Lighthouse dashboard gestart in modus {Mode}", mode);
app.Run();
