using System.Text.Json;
using _72hnopower.Domain;

namespace _72hnopower.Infrastructure.Persistence;

/// <summary>
/// Append-only journaal als JSON Lines. Elke regel wordt direct naar schijf geschreven,
/// zodat een stroomonderbreking hooguit de laatste regel kost (NFR04).
/// </summary>
public sealed class FileJournal : IJournal, IDisposable
{
    private readonly string _path;
    private readonly Lock _lock = new();
    private readonly JsonSerializerOptions _json = new(JsonSerializerDefaults.Web);
    private StreamWriter? _writer;
    public bool Replaying { get; set; }

    public FileJournal(string path)
    {
        _path = path;
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path))!);
    }

    public void Append(string kind, object record)
    {
        if (Replaying) return;
        var line = JsonSerializer.Serialize(new { k = kind, d = record }, _json);
        lock (_lock)
        {
            _writer ??= Open();
            _writer.WriteLine(line);
            _writer.Flush();
        }
    }

    private StreamWriter Open()
    {
        // Eindigt het bestand midden in een regel (stroomuitval), dan eerst een nieuwe regel beginnen.
        var halfLine = false;
        if (File.Exists(_path))
        {
            using var check = File.OpenRead(_path);
            if (check.Length > 0) { check.Seek(-1, SeekOrigin.End); halfLine = check.ReadByte() != '\n'; }
        }
        var writer = new StreamWriter(new FileStream(_path, FileMode.Append, FileAccess.Write, FileShare.Read, 4096, FileOptions.WriteThrough));
        if (halfLine) writer.WriteLine();
        return writer;
    }

    public IEnumerable<(string Kind, string Json)> ReadAll()
    {
        if (!File.Exists(_path)) yield break;
        using var reader = new StreamReader(new FileStream(_path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite));
        string? line;
        while ((line = reader.ReadLine()) != null)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            JsonElement root;
            try { root = JsonDocument.Parse(line).RootElement; }
            catch (JsonException) { continue; } // half geschreven laatste regel na stroomuitval
            yield return (root.GetProperty("k").GetString()!, root.GetProperty("d").GetRawText());
        }
    }

    public void Dispose() { lock (_lock) _writer?.Dispose(); }
}
