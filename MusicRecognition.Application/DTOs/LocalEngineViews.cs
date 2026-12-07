namespace MusicRecognition.Application.DTOs;

// 本机引擎状态只返回版本、检查结果和可读提示，不返回安装路径或令牌。
public sealed record LocalEngineCheckView(string Id, string Status, string? Detail);

public sealed record LocalEngineStatusView(
    bool Enabled,
    string State,
    string? EngineVersion,
    string? AdapterVersion,
    string? PythonVersion,
    string? PopplerVersion,
    DateTimeOffset? GeneratedAt,
    IReadOnlyList<LocalEngineCheckView> Checks);

public sealed record LocalEngineProvisionRequest(string Mode, string? ExistingRoot, string? Proxy);

public sealed record LocalEngineStorageView(long CacheBytes, int CacheFiles, long LogBytes, int LogFiles);

public sealed record LocalEngineCleanupRequest(bool Cache, bool Logs);

public sealed record LocalEngineOperationView(
    string Id,
    string Mode,
    string State,
    int Progress,
    string Message,
    string? ErrorCode,
    DateTimeOffset StartedAt,
    DateTimeOffset? FinishedAt);
