using Npgsql;

namespace MusicRecognition.Infrastructure.BackgroundJobs;

// 同一任务的识谱与导出用 PostgreSQL 会话级 advisory lock 串行化。
// 与 Hangfire 的行锁不同，advisory lock 在数据库连接断开时由 PostgreSQL 立即释放：
// Worker 被强杀后，新 Worker 不需要等待 10 分钟锁过期就能接手任务。
public sealed class ScoreTaskLock : IAsyncDisposable
{
    private readonly NpgsqlConnection connection;
    private readonly string key;
    private bool released;

    private ScoreTaskLock(NpgsqlConnection connection, string key)
    {
        this.connection = connection;
        this.key = key;
    }

    public static async Task<ScoreTaskLock> AcquireAsync(string connectionString, Guid taskId, CancellationToken ct)
    {
        var connection = new NpgsqlConnection(connectionString);
        await connection.OpenAsync(ct);
        var key = "score:" + taskId.ToString("N");
        try
        {
            await using var command = new NpgsqlCommand("SELECT pg_advisory_lock(hashtextextended(@key, 0))", connection);
            command.Parameters.AddWithValue("key", key);
            await command.ExecuteNonQueryAsync(ct);
        }
        catch
        {
            await connection.DisposeAsync();
            throw;
        }
        return new ScoreTaskLock(connection, key);
    }

    public async ValueTask DisposeAsync()
    {
        if (released) return;
        released = true;
        try
        {
            await using var command = new NpgsqlCommand("SELECT pg_advisory_unlock(hashtextextended(@key, 0))", connection);
            command.Parameters.AddWithValue("key", key);
            await command.ExecuteNonQueryAsync();
        }
        catch
        {
            // 连接已断开时 PostgreSQL 会自动释放会话锁；清理失败不掩盖任务结果。
        }
        await connection.DisposeAsync();
    }
}
