using _72hnopower.Domain;

namespace _72hnopower.Application;

// Leesmodellen voor de API. De UI rekent zo min mogelijk zelf.

public sealed record NodeDto(string Id, string Name, string Area, double X, double Y, string Health, string HealthText,
    int? Battery, int Crowd, string CrowdLevel, int OpenAlerts, DateTimeOffset? LastSeen, string Age, string? Source);

public sealed record AttentionDto(string Kind, string Title, string Where, string Meta, string Link);

public sealed record KpiDto(int Online, int Total, string OnlineSub, int LowBattery, string LowBatterySub,
    int OpenAlerts, string OpenAlertsSub, string LastMessage, string LastMessageSub);

public sealed record OverviewDto(KpiDto Kpis, IReadOnlyList<NodeDto> Nodes, IReadOnlyList<AttentionDto> Attention,
    DateTimeOffset Now, DateTimeOffset? OutageStartedAt, DateTimeOffset? LastPacketAt, string Mode, string Channel);

public sealed record AlertDto(int Id, string Title, string NodeId, string NodeName, DateTimeOffset ReceivedAt, string Status,
    string Source, int Count, string? PickedUpBy, IReadOnlyList<string> Route, int? Rssi, double? Snr, IReadOnlyList<LogLine> Log);

public sealed record SentDto(int Id, string Title, DateTimeOffset SentAt, string SentBy, string TargetLabel, int Acked, int Total,
    IReadOnlyList<string> Missing, bool TimedOut, string? FreeText);

public sealed record TemplateDto(byte Id, string Label, string Title, string Text, string Icon, IReadOnlyDictionary<string, string> Translations, bool FreeText);

public sealed record AreaDto(string Name, int Count);

public sealed record MessagesDto(IReadOnlyList<AlertDto> Alerts, IReadOnlyList<SentDto> Sent, IReadOnlyList<TemplateDto> Templates,
    IReadOnlyList<AreaDto> Areas, IReadOnlyList<NodeDto> Nodes);

public sealed record SampleDto(DateTimeOffset At, int Battery, int Millivolt, int Crowd);

public sealed record NodeLogDto(DateTimeOffset At, string Direction, string Type, string Body, string Status);

public sealed record NodeDetailDto(NodeDto Node, int? Millivolt, string? Remaining, uint HighestSequence, IReadOnlyList<uint> Gaps,
    IReadOnlyList<SampleDto> Samples, IReadOnlyList<NodeLogDto> Log, TemplateDto? Showing, int ShowingId, DateTimeOffset? ShowingAt,
    IReadOnlyList<string> Route, int? Rssi, double? Snr, int? Hops);

public sealed class DashboardQueries(
    INodeRepository nodes,
    IStatusRepository status,
    IAlertRepository alerts,
    IMessageRepository messages,
    ITemplateRepository templates,
    IClock clock,
    DashboardOptions options,
    IngestPipeline pipeline,
    IOutboundChannel channel,
    RuntimeInfo runtime)
{
    private static string Hm(DateTimeOffset t) => t.ToLocalTime().ToString("HH:mm");

    public NodeDto ToDto(Node n)
    {
        var s = status.Get(n.Id);
        var now = clock.Now;
        var h = StatusRules.Health(s, now, options);
        var open = alerts.All().Count(a => a.NodeId == n.Id && a.Status != AlertStatus.Afgehandeld);
        var crowd = h == NodeHealth.GeenContact ? 0 : s.CrowdCount;
        var level = h == NodeHealth.GeenContact || s.LastSeen is null ? "-"
            : crowd >= options.HighCrowd ? "hoog" : crowd >= options.HighCrowd / 2 ? "midden" : "laag";
        return new NodeDto(n.Id, n.Name, n.Area, n.X, n.Y,
            h switch { NodeHealth.Online => "ok", NodeHealth.AccuLaag => "warn", NodeHealth.GeenContact => "off", _ => "unknown" },
            h switch { NodeHealth.Online => "online", NodeHealth.AccuLaag => "accu laag", NodeHealth.GeenContact => "geen contact", _ => "nog geen data" },
            s.BatteryPercent, crowd, level, open, s.LastSeen,
            StatusRules.Age(s.LastSeen, now, options).ToString().ToLowerInvariant(), s.LastSource?.ToString());
    }

    public OverviewDto Overview()
    {
        var now = clock.Now;
        var list = nodes.All().Select(ToDto).ToList();
        var off = list.Where(n => n.Health == "off").ToList();
        var low = list.Where(n => n.Health == "warn").OrderBy(n => n.Battery).ToList();
        var openAlerts = alerts.All().Where(a => a.Status != AlertStatus.Afgehandeld).ToList();
        var last = messages.All().LastOrDefault();

        var kpis = new KpiDto(
            list.Count(n => n.Health is "ok" or "warn"), list.Count,
            off.Count == 0 ? "alle palen geven een signaal"
                : $"{off.Count} {(off.Count == 1 ? "paal" : "palen")} zonder contact sinds {Hm(off.Min(n => n.LastSeen) ?? now)}",
            low.Count,
            low.Count == 0 ? "geen accu onder de drempel" : $"Laagste: {low[0].Id} {low[0].Name}, {low[0].Battery}%",
            openAlerts.Count,
            openAlerts.Count == 0 ? "geen open meldingen"
                : string.Join(" · ", openAlerts.GroupBy(a => a.Kind).Select(g => $"{g.Count()} {KindShort(g.Key)}")),
            last is null ? "–" : $"{last.Acks.Count} / {last.Targets.Count}",
            last is null ? "nog geen bericht verstuurd" : $"“{templates.Find(last.TemplateId)?.Label}” · {Hm(last.SentAt)} · #{last.Id:0000}");

        return new OverviewDto(kpis, list, Attention(list, openAlerts), now, runtime.OutageStartedAt,
            pipeline.LastPacketAt, runtime.Mode, channel.Name);
    }

    private List<AttentionDto> Attention(List<NodeDto> list, List<Alert> openAlerts)
    {
        var items = new List<AttentionDto>();
        foreach (var a in openAlerts.OrderBy(a => a.Status).ThenByDescending(a => a.ReceivedAt))
        {
            var n = nodes.Find(a.NodeId)!;
            items.Add(new AttentionDto(a.Status == AlertStatus.Nieuw ? "crit" : "warn", KindTitle(a.Kind),
                $"{n.Id} {n.Name} · {SourceText(a.Source)}",
                $"{Hm(a.ReceivedAt)} · {a.Status.ToString().ToLowerInvariant()}{(a.PickedUpBy is null ? "" : " door " + a.PickedUpBy)}" +
                (a.Count > 1 ? $" · {a.Count}×" : ""), $"#/berichten/{a.Id}"));
        }
        foreach (var n in list.Where(n => n.Health == "warn").OrderBy(n => n.Battery))
        {
            var rest = StatusRules.EstimateRemaining(status.Samples(n.Id));
            items.Add(new AttentionDto("warn", $"Accu {n.Battery}%", $"{n.Id} {n.Name}",
                rest is null ? "accuwissel plannen" : $"ca. {Math.Round(rest.Value.TotalHours)} uur resterend", $"#/paal/{n.Id}"));
        }
        foreach (var n in list.Where(n => n.Health == "off"))
            items.Add(new AttentionDto("off", "Geen contact", $"{n.Id} {n.Name}",
                n.LastSeen is null ? "nog nooit gezien" : $"laatste heartbeat {Hm(n.LastSeen.Value)}", $"#/paal/{n.Id}"));
        foreach (var m in messages.All().Where(m => TimedOut(m) && m.Acks.Count < m.Targets.Count).TakeLast(3))
        {
            var missing = m.Targets.Where(t => !m.Acks.ContainsKey(t)).ToList();
            items.Add(new AttentionDto("off", $"Bericht #{m.Id:0000} niet bevestigd", string.Join(", ", missing.Take(6)),
                $"{m.Acks.Count}/{m.Targets.Count} bevestigd · verstuurd {Hm(m.SentAt)}", "#/berichten"));
        }
        var busy = list.Where(n => n.CrowdLevel == "hoog").ToList();
        if (busy.Count > 0)
            items.Add(new AttentionDto("info", "Drukte hoog", string.Join(", ", busy.Select(b => b.Id)),
                "teller verbindingen, geen MAC-adressen", "#/overzicht"));
        return items;
    }

    private bool TimedOut(OutboundMessage m) => clock.Now - m.SentAt > options.AckTimeout;

    public MessagesDto Messages()
    {
        var alertDtos = alerts.All().OrderBy(a => a.Status).ThenByDescending(a => a.ReceivedAt).Select(ToDto).ToList();
        var sent = messages.All().OrderByDescending(m => m.Id).Select(m => new SentDto(m.Id,
            templates.Find(m.TemplateId)?.Label ?? "?", m.SentAt, m.SentBy, m.TargetLabel, m.Acks.Count, m.Targets.Count,
            m.Targets.Where(t => !m.Acks.ContainsKey(t)).ToList(), TimedOut(m), m.FreeText)).ToList();
        var areas = nodes.All().GroupBy(n => n.Area).Select(g => new AreaDto(g.Key, g.Count())).ToList();
        return new MessagesDto(alertDtos, sent, templates.All().Select(ToDto).ToList(), areas, nodes.All().Select(ToDto).ToList());
    }

    public NodeDetailDto? Detail(string id)
    {
        var n = nodes.Find(id);
        if (n is null) return null;
        var s = status.Get(n.Id);
        var samples = status.Samples(n.Id);
        var rest = StatusRules.EstimateRemaining(samples);

        var log = new List<NodeLogDto>();
        foreach (var a in alerts.All().Where(a => a.NodeId == n.Id))
            log.Add(new NodeLogDto(a.ReceivedAt, "in", "melding", KindTitle(a.Kind) + (a.Count > 1 ? $" ({a.Count}×)" : ""), a.Status.ToString().ToLowerInvariant()));
        foreach (var m in messages.All().Where(m => m.Targets.Contains(n.Id)))
        {
            var label = templates.Find(m.TemplateId)?.Label ?? "?";
            log.Add(new NodeLogDto(m.SentAt, "uit", "bericht", $"#{m.Id:0000} {label}", m.Acks.ContainsKey(n.Id) ? "bevestigd" : TimedOut(m) ? "niet bevestigd" : "onderweg"));
            if (m.Acks.TryGetValue(n.Id, out var at)) log.Add(new NodeLogDto(at, "in", "bevestiging", $"#{m.Id:0000} getoond", "ok"));
        }
        foreach (var hb in samples.TakeLast(4))
            log.Add(new NodeLogDto(hb.At, "in", "heartbeat", $"accu {hb.BatteryPercent}% · {hb.BatteryMillivolt / 1000.0:0.00} V · drukte {hb.CrowdCount}", "ok"));

        var shownMsg = messages.Find(s.LastShownMessageId);
        var shownTpl = shownMsg is null ? null : templates.Find(shownMsg.TemplateId);
        if (shownTpl is { FreeText: true } && shownMsg?.FreeText is { } ft) shownTpl = shownTpl with { Text = ft };

        return new NodeDetailDto(ToDto(n), s.BatteryMillivolt, rest is null ? null : $"ca. {Math.Round(rest.Value.TotalHours)} uur",
            s.HighestSequence, IngestPipeline.Gaps(s),
            samples.TakeLast(48).Select(x => new SampleDto(x.At, x.BatteryPercent, x.BatteryMillivolt, x.CrowdCount)).ToList(),
            log.OrderByDescending(l => l.At).Take(14).ToList(),
            shownTpl is null ? null : ToDto(shownTpl), s.LastShownMessageId, shownMsg?.SentAt,
            s.LastLink?.Route ?? [], s.LastLink?.Rssi, s.LastLink?.Snr, s.LastLink?.Hops);
    }

    private AlertDto ToDto(Alert a)
    {
        var n = nodes.Find(a.NodeId)!;
        return new AlertDto(a.Id, KindTitle(a.Kind), n.Id, n.Name, a.ReceivedAt, a.Status.ToString(), SourceText(a.Source), a.Count,
            a.PickedUpBy, a.Link?.Route ?? [n.Id, "Gateway"], a.Link?.Rssi, a.Link?.Snr, a.Log);
    }

    private static TemplateDto ToDto(Template t) => new(t.Id, t.Label, t.Title, t.Text, t.Icon, t.Translations, t.FreeText);

    public static string KindTitle(AlertKind k) => k switch
    {
        AlertKind.MedischeHulp => "Medische hulp",
        AlertKind.Drinkwater => "Drinkwater nodig",
        AlertKind.Vervoer => "Vervoer naar noodsteunpunt",
        AlertKind.Voedsel => "Voedsel nodig",
        _ => "Hulpvraag"
    };

    private static string KindShort(AlertKind k) => k switch
    {
        AlertKind.MedischeHulp => "medisch", AlertKind.Drinkwater => "drinkwater", AlertKind.Vervoer => "vervoer",
        AlertKind.Voedsel => "voedsel", _ => "overig"
    };

    private static string SourceText(DataSource s) => s switch
    {
        DataSource.LoRa => "via LoRa", DataSource.Bundle => "via GET-bundel", DataSource.Ip => "via IP-sync", _ => "simulator"
    };
}

/// <summary>Gegevens over hoe deze instantie draait (simulator of Meshtastic).</summary>
public sealed class RuntimeInfo
{
    public string Mode { get; set; } = "Simulator";
    public DateTimeOffset? OutageStartedAt { get; set; }
}
