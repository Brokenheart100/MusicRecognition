namespace MusicRecognition.Infrastructure.Configuration;

// 本地 Agent 协调层的配置，对应配置文件里的 Agent 节。
// 默认关闭；只有显式打开并配置注册令牌后，服务器才接受外部设备领取识谱任务。
public sealed class AgentOptions
{
    public bool Enabled { get; set; }
    // 设备注册时出示的共享注册令牌；生产环境应由部署平台注入，不能写进仓库。
    public string EnrollmentToken { get; set; } = "";
    // 一次领取的租约时长；Agent 必须在此期间持续心跳，否则任务会被回收。
    public int LeaseSeconds { get; set; } = 300;
    public int MaxConcurrentTasksPerDevice { get; set; } = 1;
    // 当前没有账号体系，owner 由注册请求自称；接入账号后应改为服务端身份。
    public int MaxActiveTasksPerOwner { get; set; } = 2;
    public int MaxActiveTasks { get; set; } = 8;
    // 服务器要求 Agent 使用的识谱引擎版本；不匹配的产物会被拒绝。
    public string ExpectedEngine { get; set; } = "Audiveris 5.11.0";
    // Kestrel 全局请求体上限是 21 MiB；产物上限保持在它之下。
    public long MaxArtifactBytes { get; set; } = 20 * 1024 * 1024;
    public long MaxSnapshotBytes { get; set; } = 16 * 1024 * 1024;

    // 启动时校验明显不合理的配置，避免运行到一半才发现租约或配额不可用。
    public void Validate()
    {
        if (!Enabled) return;
        if (EnrollmentToken.Length is < 16 or > 200)
            throw new InvalidOperationException("Agent:EnrollmentToken must be 16..200 characters when Agent:Enabled is true.");
        if (LeaseSeconds is < 30 or > 3600)
            throw new InvalidOperationException("Agent:LeaseSeconds must be 30..3600.");
        if (MaxConcurrentTasksPerDevice is < 1 or > 8 || MaxActiveTasksPerOwner is < 1 or > 32 || MaxActiveTasks is < 1 or > 128)
            throw new InvalidOperationException("Agent concurrency limits are out of range.");
        if (MaxArtifactBytes is < 1024 or > 20 * 1024 * 1024 || MaxSnapshotBytes is < 1024 or > 16 * 1024 * 1024)
            throw new InvalidOperationException("Agent artifact size limits are out of range.");
        if (string.IsNullOrWhiteSpace(ExpectedEngine) || ExpectedEngine.Length > 80)
            throw new InvalidOperationException("Agent:ExpectedEngine is required.");
    }
}