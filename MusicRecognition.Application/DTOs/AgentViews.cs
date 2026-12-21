namespace MusicRecognition.Application.DTOs;

// 设备注册请求：平台和引擎版本用于兼容性判断，owner 当前只是配额分组。
public sealed record AgentRegistrationRequest(string Name, string Owner, string EngineVersion, string Platform);
public sealed record AgentDeviceCredential(Guid DeviceId, string Token, DateTimeOffset CreatedAt);

// 可领取任务摘要；不返回服务器数据库或内部路径。
public sealed record AgentTaskSummary(Guid TaskId, string FileName, string Extension, string State,
    string Preprocessing, string Engine, string MusicFamily, long SizeBytes, DateTimeOffset CreatedAt);

public sealed record AgentArtifactSpec(string Name, long MaxBytes);
public sealed record AgentLeaseView(string Token, DateTimeOffset ExpiresAt, int HeartbeatSeconds, int ClaimCount);
public sealed record AgentSourceReference(string Path, string Sha256, long SizeBytes);

// 任务 manifest：原谱地址、哈希、期望引擎、租约和允许上传的产物清单。
public sealed record AgentTaskManifest(Guid TaskId, string FileName, string Extension,
    AgentSourceReference Source, string ExpectedEngine, string Preprocessing, string MusicFamily,
    AgentLeaseView Lease, AgentArtifactSpec[] Artifacts, string EngineKind = "Audiveris");

public sealed record AgentHeartbeatView(string State, bool CancelRequested, DateTimeOffset ExpiresAt);
public sealed record AgentFailureRequest(string Code, string? Message);
public sealed record AgentFailureView(Guid TaskId, string State, string? ErrorCode, string? ErrorMessage);
public sealed record AgentCompletionView(Guid TaskId, string State, int Revision);
public sealed record AgentArtifactReceipt(string Name, string Sha256, long SizeBytes);
public sealed record AgentSourceFile(string Path, string ContentType, string DownloadName);