using Npgsql;

namespace MusicRecognition.Infrastructure.BackgroundJobs;

// 多实例部署时只让一个调度员扫描 outbox：会话级 advisory lock 在连接断开时由 PostgreSQL 自动释放。
public sealed class DispatchLock : IAsyncDisposable
{
    private const string LockName = "music-dispatch";
    private readonly NpgsqlConnection connection;
    private bool released;

    private DispatchLock(NpgsqlConnection connection) => this.connection = connection;

    public static async Task<DispatchLock> AcquireAsync(string connectionString, CancellationToken ct)
    {
        var connection = new NpgsqlConnection(connectionString);
        await connection.OpenAsync(ct);
        try
        {
            await using var command = new NpgsqlCommand("SELECT pg_advisory_lock(hashtextextended(@key, 0))", connection);
            command.Parameters.AddWithValue("key", LockName);
            await command.ExecuteNonQueryAsync(ct);
        }
        catch
        {
            await connection.DisposeAsync();
            throw;
        }
        return new DispatchLock(connection);
    }

    public async ValueTask DisposeAsync()
    {
        if (released) return;
        released = true;
        try
        {
            await using var command = new NpgsqlCommand("SELECT pg_advisory_unlock(hashtextextended(@key, 0))", connection);
            command.Parameters.AddWithValue("key", LockName);
            await command.ExecuteNonQueryAsync();
        }
        catch
        {
            // 连接已断开时 PostgreSQL 会自动释放会话锁；清理失败不掩盖任务结果。
        }
        await connection.DisposeAsync();
    }
}
