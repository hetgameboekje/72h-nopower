namespace _72hnopower.Domain;

/// <summary>Drempels uit appsettings.json (configuratie in plaats van code).</summary>
public sealed class DashboardOptions
{
    public string CoordinationPoint { get; set; } = "Coördinatiepunt";
    public DateTimeOffset? OutageStartedAt { get; set; }
    /// <summary>Verwachte tijd tussen heartbeats. Docs: 1× per uur via LoRa; simulator sneller.</summary>
    public TimeSpan HeartbeatInterval { get; set; } = TimeSpan.FromHours(1);
    public int MissedHeartbeatsForNoContact { get; set; } = 2;
    public int LowBatteryPercent { get; set; } = 25;
    public TimeSpan AckTimeout { get; set; } = TimeSpan.FromMinutes(10);
    public int HighCrowd { get; set; } = 40;
}

/// <summary>Pure regels, los testbaar (NFR07).</summary>
public static class StatusRules
{
    public static NodeHealth Health(NodeStatus s, DateTimeOffset now, DashboardOptions o)
    {
        if (s.LastSeen is null) return NodeHealth.Onbekend;
        var noContactAfter = o.HeartbeatInterval * o.MissedHeartbeatsForNoContact;
        if (now - s.LastSeen.Value > noContactAfter) return NodeHealth.GeenContact;
        if (s.BatteryPercent is { } b && b < o.LowBatteryPercent) return NodeHealth.AccuLaag;
        return NodeHealth.Online;
    }

    /// <summary>
    /// Stoplicht: groen &lt; 15 min, oranje &lt; 30, rood &lt; 60, zwart daarna.
    /// Geschaald naar het heartbeat-interval (de minuten in de README gaan uit van 10 min per heartbeat).
    /// </summary>
    public static DataAge Age(DateTimeOffset? lastSeen, DateTimeOffset now, DashboardOptions o)
    {
        if (lastSeen is null) return DataAge.Zwart;
        var factor = o.HeartbeatInterval.TotalMinutes / 10.0;
        var minutes = (now - lastSeen.Value).TotalMinutes / factor;
        return minutes switch
        {
            < 15 => DataAge.Groen,
            < 30 => DataAge.Oranje,
            < 60 => DataAge.Rood,
            _ => DataAge.Zwart
        };
    }

    /// <summary>Grove schatting resterende tijd uit het accuverloop (lineair).</summary>
    public static TimeSpan? EstimateRemaining(IReadOnlyList<HeartbeatSample> samples)
    {
        if (samples.Count < 2) return null;
        var first = samples[Math.Max(0, samples.Count - 12)];
        var last = samples[^1];
        var hours = (last.At - first.At).TotalHours;
        var drop = first.BatteryPercent - last.BatteryPercent;
        if (hours <= 0 || drop <= 0) return null;
        return TimeSpan.FromHours(last.BatteryPercent / (drop / hours));
    }
}
