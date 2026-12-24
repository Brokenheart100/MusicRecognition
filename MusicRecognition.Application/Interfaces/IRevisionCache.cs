using MusicRecognition.Application.DTOs;

namespace MusicRecognition.Application.Interfaces;

// 已就绪修订的只读缓存端口。修订一旦 Ready 就不再变化，因此可按（任务 ID、版本号）缓存；
// 缓存只是加速，未命中或不可用时由用例回源数据库。
public interface IRevisionCache
{
    Task<RevisionView?> GetAsync(Guid jobId, int version, CancellationToken ct);
    Task SetAsync(Guid jobId, int version, RevisionView revision, CancellationToken ct);
}
