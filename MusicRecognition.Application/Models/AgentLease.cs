namespace MusicRecognition.Application;

// 任务租约：同一时刻只允许一台设备处理一个任务。
// 租约令牌同样只存哈希；心跳会延长 ExpiresAt，过期后调度回收器把任务放回队列。
public sealed class AgentLease
{
    public Guid TaskId { get; set; }
    public Guid DeviceId { get; set; }
    public string TokenHash { get; set; } = "";
    // Leased 正在处理，Completed 已完成，Released 主动释放或过期，Failed 终态失败。
    public string State { get; set; } = "Leased";
    public int ClaimCount { get; set; }
    public DateTimeOffset ClaimedAt { get; set; } = DateTimeOffset.UtcNow;
    public DateTimeOffset ExpiresAt { get; set; } = DateTimeOffset.UtcNow;
    public DateTimeOffset LastHeartbeatAt { get; set; } = DateTimeOffset.UtcNow;
    public DateTimeOffset? CompletedAt { get; set; }
    public string? ErrorCode { get; set; }
}