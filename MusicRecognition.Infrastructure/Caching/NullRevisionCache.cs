using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Interfaces;

namespace MusicRecognition.Infrastructure.Caching;

// 未配置 Redis 时的空实现：读取始终未命中，写入直接忽略。
public sealed class NullRevisionCache : IRevisionCache
{
    public static readonly NullRevisionCache Instance = new();

    private NullRevisionCache() { }

    public Task<RevisionView?> GetAsync(Guid jobId, int version, CancellationToken ct) => Task.FromResult<RevisionView?>(null);

    public Task SetAsync(Guid jobId, int version, RevisionView revision, CancellationToken ct) => Task.CompletedTask;
}
