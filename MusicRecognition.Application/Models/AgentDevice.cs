namespace MusicRecognition.Application;

// 一台被允许领取任务的设备。数据库只保存令牌哈希，明文只在注册响应里返回一次。
// Owner 是注册时自报的配额分组；接入账号体系后应替换为服务端确认的身份。
public sealed class AgentDevice
{
    public Guid Id { get; set; }
    public string Name { get; set; } = "";
    public string Owner { get; set; } = "";
    public string SecretHash { get; set; } = "";
    public string EngineVersion { get; set; } = "";
    public string Platform { get; set; } = "";
    public DateTimeOffset CreatedAt { get; set; } = DateTimeOffset.UtcNow;
    public DateTimeOffset LastSeenAt { get; set; } = DateTimeOffset.UtcNow;
    public DateTimeOffset? RevokedAt { get; set; }
}