using _72hnopower.Domain;
using Microsoft.AspNetCore.SignalR;

namespace _72hnopower.Presentation.Hubs;

/// <summary>Live updates naar alle open dashboards (WebSockets, geen internet nodig).</summary>
public sealed class DashboardHub : Hub;

public sealed class SignalRNotifier(IHubContext<DashboardHub> hub) : IDashboardNotifier
{
    public Task ChangedAsync(string what, string? nodeId = null) => hub.Clients.All.SendAsync("changed", what, nodeId);
}
