using System.Text.Json;
using MusicRecognition.Application.Enums;
using MusicRecognition.Infrastructure.Recognition;
using MusicRecognition.Application.Serialization;

namespace MusicRecognition.Agent;

// 本地 Agent 的命令行配置。服务器地址和注册令牌是唯一必须由用户提供的两项。
public sealed record AgentCliOptions(
    string ServerUrl,
    string EnrollmentToken,
    string Name,
    string Owner,
    string StateDirectory,
    string Workspace,
    string RuntimeRoot,
    string RepositoryRoot,
    bool Once,
    int IntervalSeconds,
    int TimeoutSeconds,
    bool ShowHelp)
{
    public static AgentCliOptions Parse(string[] args)
    {
        var values = new Dictionary<string, string?>(StringComparer.OrdinalIgnoreCase);
        for (var i = 0; i < args.Length; i++)
        {
            var arg = args[i];
            if (arg is "-h" or "--help") { values["help"] = null; continue; }
            if (!arg.StartsWith("--", StringComparison.Ordinal))
                throw new ArgumentException("Unexpected argument: " + arg);
            var key = arg[2..];
            string? value = null;
            if (i + 1 < args.Length && !args[i + 1].StartsWith("--", StringComparison.Ordinal))
            {
                value = args[++i];
            }
            values[key] = value;
        }

        var help = values.ContainsKey("help");
        var server = Get(values, "server") ?? Get(values, "server-url") ?? "";
        if (!help && string.IsNullOrWhiteSpace(server))
            throw new ArgumentException("--server is required, for example http://127.0.0.1:5090.");

        var repositoryRoot = Path.GetFullPath(Get(values, "repository-root") ?? Directory.GetCurrentDirectory());
        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var stateDirectory = Path.GetFullPath(Get(values, "state") ?? Path.Combine(localAppData, "MusicRecognition", "agent"), repositoryRoot);
        var workspace = Path.GetFullPath(Get(values, "workspace") ?? Path.Combine(stateDirectory, "work"), repositoryRoot);
        var runtimeRoot = Path.GetFullPath(Get(values, "runtime-root") ?? Path.Combine(localAppData, "MusicRecognition", "runtime"), repositoryRoot);
        var enrollment = Get(values, "enrollment-token") ?? Environment.GetEnvironmentVariable("MUSICRECOGNITION_AGENT_ENROLLMENT_TOKEN") ?? "";
        var name = Get(values, "name") ?? Environment.MachineName;
        var owner = Get(values, "owner") ?? "local";
        var once = values.ContainsKey("once");

        if (!TryInt(Get(values, "interval"), 10, 1, 300, out var interval))
            throw new ArgumentException("--interval must be an integer between 1 and 300.");
        if (!TryInt(Get(values, "timeout"), 1800, 10, 1800, out var timeout))
            throw new ArgumentException("--timeout must be an integer between 10 and 1800.");

        return new AgentCliOptions(server.TrimEnd('/'), enrollment, name, owner, stateDirectory, workspace, runtimeRoot, repositoryRoot, once, interval, timeout, help);
    }

    private static string? Get(Dictionary<string, string?> values, string key) => values.TryGetValue(key, out var value) ? value : null;

    private static bool TryInt(string? text, int fallback, int minimum, int maximum, out int value)
    {
        value = fallback;
        if (string.IsNullOrWhiteSpace(text)) return true;
        return int.TryParse(text, out value) && value >= minimum && value <= maximum;
    }

    public static void PrintUsage()
    {
        Console.WriteLine("""
MusicRecognition local agent

  dotnet run --project MusicRecognition.Agent -- --server http://127.0.0.1:5090 --enrollment-token <token>

Options:
  --server <url>             Server base URL (required unless state.json already exists).
  --enrollment-token <text>  Shared enrollment token; also MUSICRECOGNITION_AGENT_ENROLLMENT_TOKEN.
  --name <text>              Device name shown on the server (default: machine name).
  --owner <text>             Quota group (default: local).
  --runtime-root <path>      Staged runtime directory containing runtime.json.
  --repository-root <path>   Repository root containing scripts/runtime (default: current directory).
  --state <path>             Device credential directory (default: %LOCALAPPDATA%/MusicRecognition/agent).
  --workspace <path>         Local job workspace (default: <state>/work).
  --interval <seconds>       Idle polling interval, 1..300 (default: 10).
  --timeout <seconds>        Per-tool timeout, 10..1800 (default: 1800).
  --once                     Process one claimable task and exit.
  --help                     Show this help.
""");
    }
}

// 设备凭据只保存在本机状态目录，服务器只保存令牌哈希。
public sealed record AgentState(string ServerUrl, Guid DeviceId, string Token, string Name, string Owner)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    public static AgentState? Load(string directory)
    {
        var path = Path.Combine(directory, "state.json");
        if (!File.Exists(path)) return null;
        try { return JsonSerializer.Deserialize<AgentState>(File.ReadAllText(path), Json); }
        catch (JsonException) { return null; }
    }
    public void Save(string directory)
    {
        Directory.CreateDirectory(directory);
        File.WriteAllText(Path.Combine(directory, "state.json"), JsonSerializer.Serialize(this, Json));
    }
}


// 已安装 runtime.json 的只读视图；路径全部来自 P0 的 bootstrap-local-runtime.ps1。
public sealed record LocalRuntime(string EngineVersion, string EngineRoot, string AdapterClasses, string Python, string Poppler, string Font)
{
    public static LocalRuntime Load(string runtimeRoot)
    {
        var manifestPath = Path.Combine(runtimeRoot, "runtime.json");
        if (!File.Exists(manifestPath))
            throw new InvalidOperationException($"Runtime manifest not found: {manifestPath}. Run scripts/setup/bootstrap-local-runtime.ps1 first.");
        using var document = JsonDocument.Parse(File.ReadAllText(manifestPath));
        var root = document.RootElement;
        string Read(params string[] path)
        {
            var current = root;
            foreach (var part in path)
            {
                if (!current.TryGetProperty(part, out var next)) return "";
                current = next;
            }
            return current.ValueKind == JsonValueKind.String ? current.GetString() ?? "" : "";
        }
        var engine = Read("engine", "root");
        var adapter = Read("adapter", "classes");
        var python = Read("python", "executable");
        var poppler = Read("poppler", "executable");
        var font = Read("font", "path");
        foreach (var (label, path) in new[] { ("engine", engine), ("adapter", adapter), ("python", python), ("poppler", poppler), ("font", font) })
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path) && !Directory.Exists(path))
                throw new InvalidOperationException($"Runtime manifest is missing {label}: {path}");
        return new LocalRuntime(Read("engine", "version"), engine, adapter, python, poppler, font);
    }

    public MusicRecognition.Infrastructure.Configuration.RecognitionOptions CreateOptions(AgentCliOptions options) => new()
    {
        RepositoryRoot = options.RepositoryRoot,
        DataRoot = Path.Combine(options.Workspace, "jobs"),
        Python = Python,
        Pdftoppm = Poppler,
        Font = Font,
        AudiverisRoot = EngineRoot,
        AdapterClasses = AdapterClasses,
        TimeoutSeconds = options.TimeoutSeconds,
        WorkerCount = 1,
        MinimumFreeSpaceMiB = 128,
        RequireOpenCv = true
    };
}

// 解析任务 manifest 的引擎种类；旧服务器缺少 EngineKind 时使用默认值 Audiveris。
public static class AgentEngineKinds
{
    public static RecognitionEngineKind Parse(string? engineKind)
    {
        if (string.IsNullOrWhiteSpace(engineKind)) return RecognitionEngineKind.Audiveris;
        if (Enum.TryParse<RecognitionEngineKind>(engineKind.Trim(), ignoreCase: true, out var engine) && Enum.IsDefined(engine))
            return engine;
        throw new ToolFailure("invalid-engine", "任务指定的识别引擎不受支持，请升级本地 Agent 或确认任务引擎配置。");
    }
}

// ToolEngine 只依赖 ILogger；本地 Agent 不引入宿主，用一个简单的控制台实现。
public sealed class ConsoleLogger<T>(string category) : Microsoft.Extensions.Logging.ILogger<T>
{
    public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
    public bool IsEnabled(Microsoft.Extensions.Logging.LogLevel logLevel) => logLevel >= Microsoft.Extensions.Logging.LogLevel.Information;
    public void Log<TState>(Microsoft.Extensions.Logging.LogLevel logLevel, Microsoft.Extensions.Logging.EventId eventId, TState state, Exception? exception,
        Func<TState, Exception?, string> formatter)
    {
        if (!IsEnabled(logLevel)) return;
        Console.WriteLine($"{DateTimeOffset.Now:HH:mm:ss} [{logLevel}] {category}: {formatter(state, exception)}");
        if (exception is not null) Console.WriteLine(exception);
    }
}
