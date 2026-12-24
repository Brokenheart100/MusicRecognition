namespace MusicRecognition.Infrastructure.Configuration;

// Redis 修订缓存的参数，对应配置节 RevisionCache。
public sealed class RevisionCacheOptions
{
    // 已就绪修订在 Redis 中的绝对过期时间；默认 30 分钟，避免长期占用内存。
    public int TtlMinutes { get; set; } = 30;

    // 一次 Redis 失败后短暂跳过缓存尝试的秒数（0 表示不跳过）；避免故障期间每次请求都等待超时。
    public int FailureBackoffSeconds { get; set; } = 15;

    public void Validate()
    {
        if (TtlMinutes is < 1 or > 1440)
            throw new InvalidOperationException("RevisionCache:TtlMinutes must be between 1 and 1440.");
        if (FailureBackoffSeconds is < 0 or > 300)
            throw new InvalidOperationException("RevisionCache:FailureBackoffSeconds must be between 0 and 300.");
    }
}
