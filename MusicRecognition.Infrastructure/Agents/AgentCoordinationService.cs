using System.Data;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Logging;
using MusicRecognition.Application;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Domain.ValueObjects;
using MusicRecognition.Infrastructure.Configuration;
using MusicRecognition.Infrastructure.Diagnostics;

namespace MusicRecognition.Infrastructure.Agents;

// 本地 Agent 与服务器之间的协调服务：设备注册、任务领取、租约心跳、产物上传和完成确认。
// 这个服务不执行识谱，也不信任 Agent 上传的最终状态；它只验证结构、版本、哈希和数量，
// 然后把已经验证过的产物落到服务器任务目录，并写入服务器的修订记录。
public sealed class AgentCoordinationService(ScoreDb db, AgentOptions options, IScoreStorage files, ILogger<AgentCoordinationService> logger)
{
    private static readonly string[] ArtifactOrder = ["snapshot.json", "annotations.json", "metrics.json", "annotated.pdf", "score.mxl"];
    private static readonly JsonDocumentOptions JsonOptions = new() { MaxDepth = 64 };
    private static readonly HashSet<string> RetryableFailures = ["agent-timeout", "agent-offline", "upload-failed", "lease-lost"];

    // 注册设备：注册令牌只用于建立设备身份，设备令牌只返回一次，数据库只存哈希。
    public async Task<AgentDeviceCredential> RegisterAsync(AgentRegistrationRequest request, string? enrollmentToken, CancellationToken ct)
    {
        Require(options.Enabled, 503, "agent-disabled", "Agent coordination is not enabled on this server.");
        Require(!string.IsNullOrWhiteSpace(enrollmentToken) && FixedEquals(enrollmentToken.Trim(), options.EnrollmentToken), 401, "invalid-enrollment", "A valid agent enrollment token is required.");
        var name = Trim(request.Name, 120, "name");
        var owner = Trim(request.Owner, 120, "owner");
        var engine = Trim(request.EngineVersion, 64, "engineVersion");
        var platform = Trim(request.Platform, 64, "platform");
        var now = DateTimeOffset.UtcNow;
        var token = NewToken();
        var device = new AgentDevice
        {
            Id = Guid.NewGuid(), Name = name, Owner = owner, SecretHash = Hash(token), EngineVersion = engine,
            Platform = platform, CreatedAt = now, LastSeenAt = now
        };
        db.AgentDevices.Add(device);
        await db.SaveChangesAsync(ct);
        logger.LogInformation("🤝 注册本地 Agent 设备 {DeviceId}（{Name}，owner {Owner}）", device.Id, device.Name, device.Owner);
        return new(device.Id, token, device.CreatedAt);
    }

    // 设备令牌认证；所有任务接口都先走这一步，避免把数据库或内部路径暴露出去。
    public async Task<AgentDevice> AuthenticateAsync(string? deviceToken, CancellationToken ct)
    {
        Require(options.Enabled, 503, "agent-disabled", "Agent coordination is not enabled on this server.");
        Require(!string.IsNullOrWhiteSpace(deviceToken), 401, "invalid-agent-token", "X-Agent-Token is required.");
        var hash = Hash(deviceToken!.Trim());
        var device = await db.AgentDevices.SingleOrDefaultAsync(d => d.SecretHash == hash && d.RevokedAt == null, ct);
        Require(device is not null, 401, "invalid-agent-token", "The agent token is invalid or revoked.");
        return device!;
    }

    // 列出当前可领取的单页、首次识别任务；真正的抢占在 ClaimAsync 里用行锁完成。
    public async Task<AgentTaskSummary[]> ListTasksAsync(AgentDevice device, int limit, CancellationToken ct)
    {
        Require(options.Enabled, 503, "agent-disabled", "Agent coordination is not enabled on this server.");
        limit = Math.Clamp(limit, 1, 20);
        var now = DateTimeOffset.UtcNow;
        var active = db.AgentLeases.Where(l => l.State == "Leased" && l.ExpiresAt > now);
        var jobs = await db.Jobs.AsNoTracking()
            .Where(j => j.State == "Queued" && j.BackgroundId == null && !j.CancelRequested &&
                j.ParentId == null && j.PageCount <= 1 && j.CurrentRevision == 0 &&
                !active.Any(l => l.TaskId == j.Id))
            .OrderBy(j => j.CreatedAt).Take(limit).ToListAsync(ct);
        return jobs.Select(Summary).ToArray();
    }

    // 领取任务：对 Jobs 行加 FOR UPDATE，保证两台设备不会同时拿到同一个任务。
    public async Task<AgentTaskManifest> ClaimAsync(AgentDevice device, Guid taskId, CancellationToken ct)
    {
        Require(options.Enabled, 503, "agent-disabled", "Agent coordination is not enabled on this server.");
        await using var tx = await db.Database.BeginTransactionAsync(IsolationLevel.Serializable, ct);
        var job = await db.Jobs.FromSqlInterpolated($"SELECT *, xmin FROM \"Jobs\" WHERE \"Id\" = {taskId} FOR UPDATE").SingleOrDefaultAsync(ct);
        Require(job is not null, 404, "task-not-found", "Task not found.");
        Require(!job!.CancelRequested, 409, "task-cancelled", "The task was cancelled.");
        Require(job.ParentId == null && job.PageCount <= 1, 409, "multi-page-unsupported", "This server only dispatches individual single-page jobs.");
        Require(job.CurrentRevision == 0, 409, "task-already-completed", "The task already has a revision.");
        Require(job.State == "Queued", 409, "task-not-claimable", "Only queued tasks can be claimed.");
        var source = SourcePath(job);
        Require(File.Exists(source), 409, "source-missing", "The source file is missing on the server.");

        var now = DateTimeOffset.UtcNow;
        var lease = await db.AgentLeases.SingleOrDefaultAsync(l => l.TaskId == taskId, ct);
        if (lease is { State: "Leased" } && lease.ExpiresAt > now && lease.DeviceId != device.Id)
            throw new RequestFailure(409, "task-claimed", "Another device holds an active lease for this task.");
        if (lease is { State: "Completed" }) throw new RequestFailure(409, "task-already-completed", "The task is already completed.");
        if (lease is { State: "Failed" }) throw new RequestFailure(409, "task-not-claimable", "The task lease is in a terminal failure state.");

        // 配额先排除当前任务，避免重复领取自己的任务被自己的旧租约卡住。
        var deviceActive = await db.AgentLeases.CountAsync(l => l.DeviceId == device.Id && l.State == "Leased" && l.ExpiresAt > now && l.TaskId != taskId, ct);
        Require(deviceActive < options.MaxConcurrentTasksPerDevice, 429, "device-quota-exceeded", "This device already holds the maximum number of active tasks.");
        var ownerActive = await (from l in db.AgentLeases join d in db.AgentDevices on l.DeviceId equals d.Id
                                 where l.State == "Leased" && l.ExpiresAt > now && d.Owner == device.Owner && l.TaskId != taskId
                                 select l).CountAsync(ct);
        Require(ownerActive < options.MaxActiveTasksPerOwner, 429, "owner-quota-exceeded", "This owner already holds the maximum number of active tasks.");
        var totalActive = await db.AgentLeases.CountAsync(l => l.State == "Leased" && l.ExpiresAt > now && l.TaskId != taskId, ct);
        Require(totalActive < options.MaxActiveTasks, 429, "server-quota-exceeded", "The server has reached its active agent task limit.");

        var token = NewToken();
        if (lease is null)
        {
            lease = new AgentLease { TaskId = taskId, DeviceId = device.Id, TokenHash = Hash(token), ClaimCount = 1, ClaimedAt = now, ExpiresAt = now.AddSeconds(options.LeaseSeconds), LastHeartbeatAt = now };
            db.AgentLeases.Add(lease);
        }
        else
        {
            lease.DeviceId = device.Id; lease.TokenHash = Hash(token); lease.State = "Leased"; lease.ClaimCount++;
            lease.ClaimedAt = now; lease.ExpiresAt = now.AddSeconds(options.LeaseSeconds); lease.LastHeartbeatAt = now;
            lease.CompletedAt = null; lease.ErrorCode = null;
        }
        job.BackgroundId = "agent";
        job.Attempts++;
        job.UpdatedAt = now;
        await db.SaveChangesAsync(ct);
        await tx.CommitAsync(ct);
        ResetStaging(job.Id, lease.ClaimCount);
        logger.LogInformation("📥 Agent 设备 {DeviceId} 领取任务 {TaskId}，租约第 {ClaimCount} 次", device.Id, job.Id, lease.ClaimCount);
        return Manifest(job, token, lease);
    }

    public async Task<AgentHeartbeatView> HeartbeatAsync(AgentDevice device, Guid taskId, string? leaseToken, CancellationToken ct)
    {
        var (lease, job) = await RequireLeaseAsync(device, taskId, leaseToken, ct);
        var now = DateTimeOffset.UtcNow;
        if (job.CancelRequested)
        {
            job.State = "Cancelled"; job.BackgroundId = null; job.UpdatedAt = now;
            lease.State = "Released"; lease.CompletedAt = now;
            await db.SaveChangesAsync(ct);
            return new("Cancelled", true, lease.ExpiresAt);
        }
        lease.ExpiresAt = now.AddSeconds(options.LeaseSeconds);
        lease.LastHeartbeatAt = now;
        await db.SaveChangesAsync(ct);
        return new(job.State, false, lease.ExpiresAt);
    }

    public async Task<AgentSourceFile> SourceAsync(AgentDevice device, Guid taskId, string? leaseToken, CancellationToken ct)
    {
        var (_, job) = await RequireLeaseAsync(device, taskId, leaseToken, ct);
        var path = SourcePath(job);
        Require(File.Exists(path), 404, "source-not-found", "The source file is missing on the server.");
        return new(path, ContentType(job.Extension), "source" + job.Extension);
    }

    // 上传单个产物：大小和 SHA-256 必须与请求头一致；文件先写 staging，完成时才提升为正式产物。
    public async Task<AgentArtifactReceipt> UploadArtifactAsync(AgentDevice device, Guid taskId, string? leaseToken, string name, Stream body, long? contentLength, string? expectedSha, CancellationToken ct)
    {
        var (lease, job) = await RequireLeaseAsync(device, taskId, leaseToken, ct);
        var artifact = NormalizeArtifact(name);
        var limit = ArtifactLimit(artifact);
        var expected = NormalizeSha(expectedSha);
        Require(contentLength is > 0 && contentLength <= limit, 413, "artifact-too-large", "Content-Length is required and must be within the artifact limit.");
        var stage = StagingDirectory(job.Id, lease.ClaimCount);
        Directory.CreateDirectory(stage);
        var target = Path.Combine(stage, artifact);
        var sidecar = target + ".sha256";
        if (File.Exists(target))
        {
            var existing = (await File.ReadAllTextAsync(sidecar, ct)).Trim();
            Require(string.Equals(existing, expected, StringComparison.OrdinalIgnoreCase), 409, "artifact-conflict", "A different artifact with the same name was already uploaded.");
            return new(artifact, existing, new FileInfo(target).Length);
        }

        var temp = target + ".part";
        long total = 0;
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        try
        {
            await using (var file = new FileStream(temp, FileMode.Create, FileAccess.Write, FileShare.None, 81920, FileOptions.Asynchronous | FileOptions.SequentialScan))
            {
                var buffer = new byte[81920];
                int read;
                while ((read = await body.ReadAsync(buffer, ct)) > 0)
                {
                    total += read;
                    if (total > limit) throw new RequestFailure(413, "artifact-too-large", "The artifact exceeds its size limit.");
                    hash.AppendData(buffer, 0, read);
                    await file.WriteAsync(buffer.AsMemory(0, read), ct);
                }
            }
            var actual = Convert.ToHexString(hash.GetHashAndReset());
            Require(total == contentLength, 400, "artifact-length-mismatch", "The uploaded byte count does not match Content-Length.");
            Require(total > 0 && string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase), 400, "artifact-hash-mismatch", "The uploaded bytes do not match X-Content-SHA256.");
            // 不把类型校验拖到完成阶段：错误类型在上传时就拒绝并清掉 staging。
            ValidateArtifactMagic(temp, artifact);
            File.Move(temp, target);
            await File.WriteAllTextAsync(sidecar, actual, ct);
            logger.LogInformation("📦 Agent 设备 {DeviceId} 上传任务 {TaskId} 的 {Artifact}（{Size} 字节，{Hash}）", device.Id, taskId, artifact, total, actual[..12]);
            return new(artifact, actual, total);
        }
        catch (Exception e) when (e is not RequestFailure)
        {
            logger.LogWarning("Agent 产物上传失败：任务 {TaskId}，产物 {Artifact}，异常 {ExceptionDetail}", taskId, artifact, LogRedaction.Exception(e));
            throw;
        }
        finally
        {
            if (File.Exists(temp)) { try { File.Delete(temp); } catch (IOException) { } }
        }
    }

    // 上传阶段先看文件头，挡住把任意字节命名成 PDF/JSON/MXL 的请求；完整结构仍在完成阶段校验。
    private static void ValidateArtifactMagic(string path, string artifact)
    {
        Span<byte> head = stackalloc byte[16];
        int read;
        using (var stream = File.OpenRead(path)) read = stream.Read(head);
        var ok = artifact switch
        {
            "annotated.pdf" => read >= 5 && head[..5].SequenceEqual("%PDF-"u8),
            "score.mxl" => read >= 4 && head[0] == 0x50 && head[1] == 0x4B &&
                ((head[2] == 0x03 && head[3] == 0x04) || (head[2] == 0x05 && head[3] == 0x06)),
            _ => IsJsonStart(head, read),
        };
        Require(ok, 400, "artifact-type-mismatch", "The artifact content does not match its declared type.");
    }

    private static bool IsJsonStart(ReadOnlySpan<byte> head, int read)
    {
        var start = read >= 3 && head[0] == 0xEF && head[1] == 0xBB && head[2] == 0xBF ? 3 : 0;
        while (start < read && head[start] is (byte)' ' or (byte)'\t' or (byte)'\r' or (byte)'\n') start++;
        return start < read && head[start] == (byte)'{';
    }

    // 完成确认：重新校验全部产物，任何结构或版本不符都拒绝；成功后才写修订和任务状态。
    public async Task<AgentCompletionView> CompleteAsync(AgentDevice device, Guid taskId, string? leaseToken, CancellationToken ct)
    {
        await using var tx = await db.Database.BeginTransactionAsync(IsolationLevel.Serializable, ct);
        var (lease, job) = await RequireLeaseAsync(device, taskId, leaseToken, ct, allowCompleted: true);
        if (lease.State == "Completed")
        {
            await tx.CommitAsync(ct);
            return new(job.Id, job.State, job.CurrentRevision);
        }
        Require(!job.CancelRequested, 409, "task-cancelled", "The task was cancelled before completion.");
        Require(job.State == "Queued", 409, "task-not-claimable", "The task is no longer queued.");
        Require(job.CurrentRevision == 0, 409, "task-already-completed", "The task already has a revision.");

        var stage = StagingDirectory(job.Id, lease.ClaimCount);
        var snapshot = await ValidateSnapshotAsync(Path.Combine(stage, "snapshot.json"), ct);
        await ValidateAnnotationsAsync(Path.Combine(stage, "annotations.json"), snapshot, ct);
        await ValidateMetricsAsync(Path.Combine(stage, "metrics.json"), snapshot, job, ct);
        ValidatePdf(Path.Combine(stage, "annotated.pdf"));
        await ValidateMusicXmlAsync(Path.Combine(stage, "score.mxl"), ct);
        Require(SnapshotEngineMatches(job.Engine, snapshot.Engine),
            422, "engine-version-mismatch", "The revision engine does not match the expected engine.");

        var jobDir = files.JobDirectory(job.Id);
        var revisionDir = Path.Combine(jobDir, "revisions", "1");
        Require(!Directory.Exists(revisionDir), 409, "revision-exists", "Revision 1 already exists on the server.");
        var rawDir = Path.Combine(jobDir, "raw");
        var rawXml = Path.Combine(rawDir, "score.mxl");
        Require(!File.Exists(rawXml), 409, "artifact-conflict", "score.mxl already exists on the server.");
        Directory.CreateDirectory(revisionDir);
        Directory.CreateDirectory(rawDir);
        var promoted = new List<string>();
        try
        {
            Promote(Path.Combine(stage, "annotated.pdf"), Path.Combine(revisionDir, "annotated.pdf"), promoted);
            Promote(Path.Combine(stage, "annotations.json"), Path.Combine(revisionDir, "annotations.json"), promoted);
            Promote(Path.Combine(stage, "metrics.json"), Path.Combine(revisionDir, "metrics.json"), promoted);
            Promote(Path.Combine(stage, "score.mxl"), rawXml, promoted);
            db.Revisions.Add(new ScoreRevision { JobId = job.Id, Version = 1, Snapshot = ScoreJson.Write(snapshot), State = "Ready" });
            var now = DateTimeOffset.UtcNow;
            job.State = "Ready"; job.CurrentRevision = 1; job.BackgroundId = null;
            job.ErrorCode = null; job.ErrorMessage = null; job.CancelRequested = false; job.UpdatedAt = now;
            lease.State = "Completed"; lease.CompletedAt = now; lease.ExpiresAt = now; lease.LastHeartbeatAt = now;
            await db.SaveChangesAsync(ct);
            await tx.CommitAsync(ct);
        }
        catch
        {
            foreach (var path in promoted) { try { File.Delete(path); } catch (IOException) { } }
            try { if (Directory.Exists(revisionDir)) Directory.Delete(revisionDir, true); } catch (IOException) { }
            throw;
        }
        DeleteDirectory(stage);
        logger.LogInformation("✅ Agent 设备 {DeviceId} 完成任务 {TaskId}：{Notes} 个音符，产物已校验", device.Id, taskId, snapshot.Notes.Length);
        return new(job.Id, job.State, 1);
    }

    // 失败上报：区分可重试和终态，取消优先于其它原因；过期租约也允许上报，便于清理本地任务。
    public async Task<AgentFailureView> FailAsync(AgentDevice device, Guid taskId, string? leaseToken, AgentFailureRequest request, CancellationToken ct)
    {
        var (lease, job) = await RequireLeaseAsync(device, taskId, leaseToken, ct, allowCompleted: true, allowExpired: true);
        if (lease.State == "Completed") return new(job.Id, job.State, job.ErrorCode, job.ErrorMessage);
        var code = NormalizeFailureCode(request.Code);
        var message = string.IsNullOrWhiteSpace(request.Message) ? null : request.Message.Trim()[..Math.Min(request.Message.Trim().Length, 500)];
        var now = DateTimeOffset.UtcNow;
        if (job.CancelRequested || code == "agent-cancelled")
        {
            job.State = "Cancelled"; job.BackgroundId = null; job.ErrorCode = null; job.ErrorMessage = null;
            lease.State = "Released";
        }
        else if (RetryableFailures.Contains(code))
        {
            job.State = "Queued"; job.BackgroundId = null; job.ErrorCode = code; job.ErrorMessage = message;
            lease.State = "Released";
        }
        else
        {
            job.State = "Failed"; job.BackgroundId = null; job.ErrorCode = code; job.ErrorMessage = message;
            lease.State = "Failed";
        }
        job.UpdatedAt = now; lease.CompletedAt = now; lease.ErrorCode = code;
        await db.SaveChangesAsync(ct);
        logger.LogWarning("⚠️ Agent 设备 {DeviceId} 上报任务 {TaskId} 失败：{Code} {Message}；任务状态 {State}", device.Id, taskId, code, message, job.State);
        return new(job.Id, job.State, job.ErrorCode, job.ErrorMessage);
    }

    // 任务引擎与上传产物里的引擎报告必须匹配：Audiveris 保持原规则，Copisteria 接受其版本号字符串。
    private bool SnapshotEngineMatches(RecognitionEngineKind taskEngine, string? reported) => taskEngine switch
    {
        RecognitionEngineKind.Audiveris => !string.IsNullOrWhiteSpace(reported) &&
            (reported.Contains("Audiveris", StringComparison.OrdinalIgnoreCase) || string.Equals(reported, options.ExpectedEngine, StringComparison.OrdinalIgnoreCase)),
        RecognitionEngineKind.Copisteria => !string.IsNullOrWhiteSpace(reported) && reported.Contains("Copisteria", StringComparison.OrdinalIgnoreCase),
        _ => false
    };

    private bool MetricsEngineMatches(RecognitionEngineKind taskEngine, string? reported) => taskEngine switch
    {
        RecognitionEngineKind.Audiveris => string.Equals(reported, options.ExpectedEngine, StringComparison.OrdinalIgnoreCase),
        RecognitionEngineKind.Copisteria => !string.IsNullOrWhiteSpace(reported) && reported.Contains("Copisteria", StringComparison.OrdinalIgnoreCase),
        _ => false
    };

    // 校验 revision 响应里的 score 对象；服务器的快照以这里验证后的结构为准。
    private async Task<ScoreSnapshot> ValidateSnapshotAsync(string path, CancellationToken ct)
    {
        var bytes = await ReadArtifactAsync(path, options.MaxSnapshotBytes, ct);
        try
        {
            using var doc = JsonDocument.Parse(bytes, JsonOptions);
            var root = doc.RootElement;
            Require(root.TryGetProperty("score", out var score) && score.ValueKind == JsonValueKind.Object, 422, "invalid-snapshot", "snapshot.json must contain a score object.");
            var parsed = ScoreJson.Read<ScoreSnapshot>(score.GetRawText());
            Require(parsed is not null && parsed.Width > 0 && parsed.Height > 0 && parsed.Interline > 0, 422, "invalid-snapshot", "The snapshot page geometry is invalid.");
            var snapshot = parsed!;
            Require(!string.IsNullOrWhiteSpace(snapshot.Engine), 422, "invalid-snapshot", "The snapshot engine is required.");
            var numbering = snapshot.Numbering;
            Require(numbering is not null, 422, "invalid-snapshot", "The snapshot numbering options are required.");
            numbering!.Validate();
            var notes = snapshot.Notes ?? [];
            Require(notes.Length <= 10000, 422, "invalid-snapshot", "The snapshot contains too many notes.");
            var ids = new HashSet<Guid>();
            foreach (var item in notes)
            {
                Require(item is not null, 422, "invalid-snapshot", "Snapshot notes must not be null.");
                var note = item!;
                Require(note.Id != Guid.Empty && ids.Add(note.Id), 422, "invalid-snapshot", "Snapshot note IDs must be non-empty and unique.");
                var b = note.Bounds;
                Require(double.IsFinite(b.X) && double.IsFinite(b.Y) && double.IsFinite(b.Width) && double.IsFinite(b.Height) &&
                    b.Width > 0 && b.Height > 0 && b.X >= 0 && b.Y >= 0 && b.X + b.Width <= snapshot.Width + 1 && b.Y + b.Height <= snapshot.Height + 1,
                    422, "invalid-snapshot", "Snapshot note bounds must be inside the page.");
            }
            snapshot.AnnotationStyle?.Validate();
            if (snapshot.Warnings is null) snapshot = snapshot with { Warnings = [] };
            return snapshot;
        }
        catch (JsonException e)
        {
            throw new RequestFailure(422, "invalid-snapshot", "snapshot.json is not valid JSON: " + e.Message);
        }
    }

    private async Task ValidateAnnotationsAsync(string path, ScoreSnapshot snapshot, CancellationToken ct)
    {
        var bytes = await ReadArtifactAsync(path, Math.Min(options.MaxArtifactBytes, 20 * 1024 * 1024), ct);
        try
        {
            using var doc = JsonDocument.Parse(bytes, JsonOptions);
            var root = doc.RootElement;
            Require(root.TryGetProperty("width", out var width) && Math.Abs(width.GetDouble() - snapshot.Width) < 0.5, 422, "invalid-annotations", "annotations.json width does not match the snapshot.");
            Require(root.TryGetProperty("height", out var height) && Math.Abs(height.GetDouble() - snapshot.Height) < 0.5, 422, "invalid-annotations", "annotations.json height does not match the snapshot.");
            Require(root.TryGetProperty("annotations", out var anns) && anns.ValueKind == JsonValueKind.Array, 422, "invalid-annotations", "annotations.json must contain an annotations array.");
            Require(anns.GetArrayLength() == snapshot.Notes.Length, 422, "invalid-annotations", "Every snapshot note must have exactly one annotation.");
            var notes = snapshot.Notes.ToDictionary(n => n.Id);
            var seen = new HashSet<Guid>();
            foreach (var item in anns.EnumerateArray())
            {
                var id = Guid.Empty;
                Require(item.TryGetProperty("noteId", out var idElement) && Guid.TryParse(idElement.GetString(), out id),
                    422, "invalid-annotations", "Annotation note IDs must be present and valid.");
                Require(notes.ContainsKey(id) && seen.Add(id), 422, "invalid-annotations", "Annotation note IDs must be unique and belong to the snapshot.");
                if (item.TryGetProperty("pitch", out var pitch) && pitch.ValueKind == JsonValueKind.Object && pitch.TryGetProperty("midi", out var midi))
                    Require(midi.GetInt32() == notes[id].Pitch.Midi, 422, "invalid-annotations", "Annotation pitch does not match the snapshot note.");
            }
        }
        catch (JsonException e)
        {
            throw new RequestFailure(422, "invalid-annotations", "annotations.json is not valid JSON: " + e.Message);
        }
    }

    private async Task ValidateMetricsAsync(string path, ScoreSnapshot snapshot, ScoreJob job, CancellationToken ct)
    {
        var bytes = await ReadArtifactAsync(path, 4 * 1024 * 1024, ct);
        try
        {
            using var doc = JsonDocument.Parse(bytes, JsonOptions);
            var root = doc.RootElement;
            Require(root.TryGetProperty("headCount", out var heads) && heads.GetInt32() == snapshot.Notes.Length, 422, "invalid-metrics", "metrics.json headCount does not match the snapshot.");
            if (root.TryGetProperty("annotatedHeadCount", out var annotated)) Require(annotated.GetInt32() == snapshot.Notes.Length, 422, "invalid-metrics", "metrics.json annotatedHeadCount does not match the snapshot.");
            var hashName = job.Extension == ".pdf" ? "pdfSourceSha256" : "sourceSha256";
            Require(root.TryGetProperty(hashName, out var hash) && string.Equals(hash.GetString(), job.FileHash, StringComparison.OrdinalIgnoreCase),
                422, "invalid-metrics", "metrics.json source hash does not match the uploaded source.");
            Require(root.TryGetProperty("toolchain", out var toolchain) && toolchain.ValueKind == JsonValueKind.Object, 422, "invalid-metrics", "metrics.json must contain toolchain information.");
            Require(toolchain.TryGetProperty("engine", out var engine) && engine.ValueKind == JsonValueKind.String && MetricsEngineMatches(job.Engine, engine.GetString()),
                422, "engine-version-mismatch", "The reported engine does not match the server's expected engine.");
            if (toolchain.TryGetProperty("preprocessing", out var preprocessing))
                Require(string.Equals(preprocessing.GetString(), job.Preprocessing.ToString().ToLowerInvariant(), StringComparison.OrdinalIgnoreCase),
                    422, "invalid-metrics", "The reported preprocessing does not match the task.");
            if (toolchain.TryGetProperty("musicFamilyRequested", out var requestedFamily))
                Require(string.Equals(requestedFamily.GetString(), job.MusicFamily.ToString().ToLowerInvariant(), StringComparison.OrdinalIgnoreCase),
                    422, "invalid-metrics", "The reported music font request does not match the task.");
            if (toolchain.TryGetProperty("musicFamily", out var musicFamily))
            {
                var reportedFamily = musicFamily.GetString() ?? "";
                var matchesTask = job.MusicFamily == MusicFontFamily.Auto
                    ? string.Equals(reportedFamily, "Bravura", StringComparison.OrdinalIgnoreCase) || string.Equals(reportedFamily, "Leland", StringComparison.OrdinalIgnoreCase) || string.Equals(reportedFamily, "Primus", StringComparison.OrdinalIgnoreCase)
                    : string.Equals(reportedFamily, job.MusicFamily.ToString(), StringComparison.OrdinalIgnoreCase);
                Require(matchesTask, 422, "invalid-metrics", "The reported music font does not match the task.");
            }
        }
        catch (JsonException e)
        {
            throw new RequestFailure(422, "invalid-metrics", "metrics.json is not valid JSON: " + e.Message);
        }
    }

    private static void ValidatePdf(string path)
    {
        Require(File.Exists(path), 422, "artifact-missing", "annotated.pdf is required.");
        using var stream = File.OpenRead(path);
        var header = new byte[5];
        Require(stream.Read(header, 0, 5) == 5 && header.AsSpan().SequenceEqual("%PDF-"u8), 422, "invalid-pdf", "annotated.pdf is not a PDF file.");
    }

    private static async Task ValidateMusicXmlAsync(string path, CancellationToken ct)
    {
        Require(File.Exists(path), 422, "artifact-missing", "score.mxl is required.");
        var bytes = await ReadArtifactAsync(path, 10 * 1024 * 1024, ct);
        try
        {
            using var archive = new ZipArchive(new MemoryStream(bytes), ZipArchiveMode.Read);
            var entry = archive.Entries.FirstOrDefault(e => e.FullName.EndsWith(".xml", StringComparison.OrdinalIgnoreCase) && e.Length is > 0 and <= 4 * 1024 * 1024);
            Require(entry is not null, 422, "invalid-musicxml", "score.mxl must contain an XML entry.");
            using var reader = new StreamReader(entry!.Open(), Encoding.UTF8);
            var text = await reader.ReadToEndAsync(ct);
            Require(text.Contains("<score-partwise", StringComparison.Ordinal) || text.Contains("<score-timewise", StringComparison.Ordinal),
                422, "invalid-musicxml", "score.mxl does not contain MusicXML score data.");
        }
        catch (InvalidDataException e)
        {
            throw new RequestFailure(422, "invalid-musicxml", "score.mxl is not a readable ZIP archive: " + e.Message);
        }
    }

    private static async Task<byte[]> ReadArtifactAsync(string path, long limit, CancellationToken ct)
    {
        Require(File.Exists(path), 422, "artifact-missing", "A required agent artifact is missing: " + Path.GetFileName(path));
        var info = new FileInfo(path);
        Require(info.Length is > 0 && info.Length <= limit, 422, "artifact-too-large", "An agent artifact is empty or exceeds its size limit.");
        return await File.ReadAllBytesAsync(path, ct);
    }

    private static void Require(bool condition, int status, string code, string message)
    {
        if (!condition) throw new RequestFailure(status, code, message);
    }

    private static string Trim(string? value, int max, string field)
    {
        var text = (value ?? "").Trim();
        Require(text.Length is > 0 && text.Length <= max, 400, "invalid-" + field.ToLowerInvariant(), field + " is required and must be at most " + max + " characters.");
        return text;
    }

    private static string NormalizeArtifact(string? name)
    {
        var value = (name ?? "").Trim().ToLowerInvariant();
        Require(ArtifactOrder.Contains(value), 400, "unknown-artifact", "Unknown artifact name.");
        return value;
    }

    private long ArtifactLimit(string name) => name switch
    {
        "snapshot.json" => options.MaxSnapshotBytes,
        "annotations.json" => Math.Min(options.MaxArtifactBytes, 20 * 1024 * 1024),
        "metrics.json" => 4 * 1024 * 1024,
        "annotated.pdf" => options.MaxArtifactBytes,
        "score.mxl" => 10 * 1024 * 1024,
        _ => 0
    };

    private static string NormalizeSha(string? sha)
    {
        var value = (sha ?? "").Trim().ToUpperInvariant();
        Require(value.Length == 64 && value.All(c => c is >= '0' and <= '9' or >= 'A' and <= 'F'), 400, "invalid-artifact-hash", "X-Content-SHA256 must be a SHA-256 hex digest.");
        return value;
    }

    private static string NormalizeFailureCode(string? code)
    {
        var value = (code ?? "").Trim().ToLowerInvariant();
        return value.Length is > 0 and <= 64 ? value : "agent-failed";
    }

    private AgentTaskSummary Summary(ScoreJob job)
    {
        var path = SourcePath(job);
        return new(job.Id, job.FileName, job.Extension, job.State, job.Preprocessing.ToString().ToLowerInvariant(),
            job.Engine.ToString(), job.MusicFamily.ToString().ToLowerInvariant(), File.Exists(path) ? new FileInfo(path).Length : 0, job.CreatedAt);
    }

    private string SourcePath(ScoreJob job) => Path.Combine(files.JobDirectory(job.Id), "source" + job.Extension);

    private AgentTaskManifest Manifest(ScoreJob job, string token, AgentLease lease)
    {
        var path = SourcePath(job);
        var size = new FileInfo(path).Length;
        return new(job.Id, job.FileName, job.Extension, new("/api/agent/tasks/" + job.Id + "/source", job.FileHash, size),
            options.ExpectedEngine, job.Preprocessing.ToString().ToLowerInvariant(), job.MusicFamily.ToString().ToLowerInvariant(),
            new(token, lease.ExpiresAt, Math.Max(10, options.LeaseSeconds / 3), lease.ClaimCount),
            ArtifactOrder.Select(n => new AgentArtifactSpec(n, ArtifactLimit(n))).ToArray(), job.Engine.ToString());
    }

    private string StagingDirectory(Guid taskId, int claimCount) => Path.Combine(files.JobDirectory(taskId), "agent-staging", claimCount.ToString(System.Globalization.CultureInfo.InvariantCulture));

    private void ResetStaging(Guid taskId, int claimCount)
    {
        var root = Path.Combine(files.JobDirectory(taskId), "agent-staging");
        if (!Directory.Exists(root)) return;
        foreach (var dir in Directory.EnumerateDirectories(root))
            if (!string.Equals(Path.GetFileName(dir), claimCount.ToString(System.Globalization.CultureInfo.InvariantCulture), StringComparison.Ordinal))
                try { Directory.Delete(dir, true); } catch (IOException) { }
    }

    private static void DeleteDirectory(string path) { try { if (Directory.Exists(path)) Directory.Delete(path, true); } catch (IOException) { } }

    private static void Promote(string source, string target, List<string> promoted)
    {
        File.Move(source, target);
        promoted.Add(target);
    }

    private static string ContentType(string extension) => extension switch
    {
        ".pdf" => "application/pdf",
        ".png" => "image/png",
        ".jpg" or ".jpeg" => "image/jpeg",
        _ => "application/octet-stream"
    };

    private static string NewToken() => Convert.ToHexString(RandomNumberGenerator.GetBytes(32)).ToLowerInvariant();
    private static string Hash(string value) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(value)));

    private static bool FixedEquals(string left, string right)
    {
        var a = Encoding.UTF8.GetBytes(left); var b = Encoding.UTF8.GetBytes(right);
        return a.Length == b.Length && CryptographicOperations.FixedTimeEquals(a, b);
    }

    private async Task<(AgentLease Lease, ScoreJob Job)> RequireLeaseAsync(AgentDevice device, Guid taskId, string? leaseToken, CancellationToken ct, bool allowCompleted = false, bool allowExpired = false)
    {
        Require(!string.IsNullOrWhiteSpace(leaseToken), 401, "lease-required", "X-Agent-Lease is required.");
        var lease = await db.AgentLeases.SingleOrDefaultAsync(l => l.TaskId == taskId && l.DeviceId == device.Id, ct);
        Require(lease is not null && FixedEquals(lease.TokenHash, Hash(leaseToken!.Trim())), 409, "lease-invalid", "The lease token is invalid for this task and device.");
        var job = await db.Jobs.SingleOrDefaultAsync(j => j.Id == taskId, ct);
        Require(job is not null, 404, "task-not-found", "Task not found.");
        if (lease!.State == "Completed") { Require(allowCompleted, 409, "task-already-completed", "The lease is already completed."); return (lease, job!); }
        Require(lease.State == "Leased", 409, "lease-inactive", "The lease is no longer active.");
        Require(lease.ExpiresAt > DateTimeOffset.UtcNow || allowExpired, 409, "lease-expired", "The lease expired; reclaim the task.");
        return (lease, job!);
    }
}