using System.Globalization;
using System.Text.Json;
using MusicRecognition.Application.Authorization;
using MusicRecognition.Application.Commands;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Mappings;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Application.Validators;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;

namespace MusicRecognition.Application.Handlers;

// 乐谱用例的主实现（application service）：把"上传、查任务、读修订、保存校对、取消/重试、
// 下载产物、整份导出"这些业务步骤串起来，是 API 与数据库、识别引擎之间的中间人。
// 它只做编排和业务校验：读写交给 IScoreRepository，文件交给 IScoreStorage，
// 识别和渲染交给后台任务（Infrastructure 层），这里不直接跑任何外部程序。
// 涉及单个乐谱的方法都先做访问令牌校验（ScoreAccess），再检查任务状态和并发版本。
public sealed class ScoreService(IScoreRepository db, IScoreStorage files, IRecognitionEngine? recognition = null, IRevisionCache? revisionCache = null) : IScoreService
{
    // 把任务实体转成接口视图（DTO）；字段映射由 Mapperly 在编译期生成，避免手写列表与 DTO 漂移。
    private static JobView View(ScoreJob j) => ScoreJobMappings.ToJobView(j);
    // 多页文档的状态要由子任务汇总：任何一页还在排队或识别，整份就算进行中。
    // 单页任务直接返回，不必多查一次子任务表。
    private async Task<JobView> WithPages(ScoreJob job, CancellationToken ct)
    {
        // 下面先算出"还有页在跑"，再按取消、就绪、部分就绪的优先级归并出一个整体状态。
        var view = View(job);
        if (job.PageCount <= 1)
        {
            // 单页任务没有 Pages 列表，运行中的进度直接挂在顶层视图上；
            // 识别/排版还没开始时返回 null，由前端按状态显示 0% 或 100%。
            var recognition = job.State is "Processing" or "Cancelling"
                ? await ReadRunningProgressAsync(job.Id, JobProgressFiles.Recognition, ct)
                : null;
            var layout = job.CurrentRevision > 0
                ? await ReadRunningProgressAsync(job.Id, JobProgressFiles.Layout(job.CurrentRevision), ct)
                : null;
            return view with { RecognitionProgress = recognition, LayoutProgress = layout };
        }
        var pages = await WithPageDetailsAsync(await db.PageViewsAsync(job.Id, ct), ct);
        // running 表示还有页没结束；状态优先级：取消中 > 取消 > 处理中 > 全就绪 > 部分就绪 > 失败。
        var running = pages.Any(p => p.State is "Queued" or "Processing" or "Cancelling");
        var state = job.CancelRequested ? running ? "Cancelling" : "Cancelled" : running ? "Processing" :
            pages.All(p => p.State == "Ready") ? "Ready" : pages.Any(p => p.State == "Ready") ? "Partial" : "Failed";
        // 只有部分页就绪时标记 Partial 并给统一错误码，前端可先让用户校对已完成的页。
        return view with { Pages = pages, State = state, ErrorCode = state is "Partial" or "Failed" ? "page-recognition-failed" : null };
    }
    // 补齐每页的派生展示数据：已排版页的“未标识”数量，以及运行中识别/排版的阶段进度。
    // 未标识口径与画布的“处理未标注”和校对提醒一致；隐藏标注是用户主动隐藏的，不计入。
    // 未标识数据来自 metrics.json；进度来自 ToolEngine 写出的进度文件，缺文件/坏文件按未知处理。
    private async Task<PageJobView[]> WithPageDetailsAsync(PageJobView[] pages, CancellationToken ct)
    {
        if (pages.Length == 0) return pages;
        return await Task.WhenAll(pages.Select(async page =>
        {
            var count = page.ExportState == "Ready" ? await ReadUnannotatedCountAsync(page, ct) : null;
            var recognition = page.State is "Processing" or "Cancelling"
                ? await ReadRunningProgressAsync(page.Id, JobProgressFiles.Recognition, ct)
                : null;
            var layout = page.ExportState == "Processing" && page.CurrentRevision > 0
                ? await ReadRunningProgressAsync(page.Id, JobProgressFiles.Layout(page.CurrentRevision), ct)
                : null;
            return page with { UnannotatedCount = count, RecognitionProgress = recognition, LayoutProgress = layout };
        }));
    }
    // 读取运行中的阶段进度；运行期间封顶 99，100 只由真正的 Ready 状态表达。
    private async Task<int?> ReadRunningProgressAsync(Guid pageId, string fileName, CancellationToken ct)
    {
        var path = Path.Combine(files.JobDirectory(pageId), fileName);
        try
        {
            if (!File.Exists(path)) return null;
            await using var stream = File.OpenRead(path);
            using var report = await JsonDocument.ParseAsync(stream, cancellationToken: ct);
            var root = report.RootElement;
            if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("percent", out var element) || !element.TryGetInt32(out var value)) return null;
            return Math.Clamp(value, 0, 99);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException)
        {
            // 进度只是辅助展示，不能拖垮任务轮询；读不到时界面退回不确定进度。
            return null;
        }
    }
    // 计算单页未标识数量；排版尚未完成、页还没有修订或体检报告不可读时返回 null，界面显示占位符而不是 0。
    private async Task<int?> ReadUnannotatedCountAsync(PageJobView page, CancellationToken ct)
    {
        if (page.NoteCount is not { } notes) return null;
        var path = Path.Combine(files.JobDirectory(page.Id), "revisions", page.CurrentRevision.ToString(CultureInfo.InvariantCulture), "metrics.json");
        try
        {
            await using var stream = File.OpenRead(path);
            using var report = await JsonDocument.ParseAsync(stream, cancellationToken: ct);
            var root = report.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return null;
            // 这两个字段是所有版本都有的体检计数；缺失说明不是可用的标注指标，按未知处理。
            if (!root.TryGetProperty("manualPlacementRequired", out var pendingElement) || !pendingElement.TryGetInt32(out var pendingValue)) return null;
            if (!root.TryGetProperty("headCount", out var headElement) || !headElement.TryGetInt32(out var headValue)) return null;
            var pending = Math.Max(0, pendingValue);
            // headCount 是整页识别出的符头数（部分旧修订等于已标注数），与当前快照 notes 数的差额是跳过/未识别的符头。
            var missing = Math.Max(0, headValue - notes);
            // 旧版 layout 只记录 unrecognized-head:N；它可能与按符头差额算出的缺失重复，取较大值而不是相加。
            var unrecognized = 0;
            if (root.TryGetProperty("engineWarnings", out var warnings) && warnings.ValueKind == JsonValueKind.Array)
            {
                foreach (var warning in warnings.EnumerateArray())
                {
                    if (warning.ValueKind != JsonValueKind.String || warning.GetString() is not { } text || !text.StartsWith("unrecognized-head:", StringComparison.Ordinal)) continue;
                    if (int.TryParse(text.AsSpan("unrecognized-head:".Length), NumberStyles.None, CultureInfo.InvariantCulture, out var value)) unrecognized = Math.Max(unrecognized, value);
                }
            }
            return Math.Max(missing, unrecognized) + pending;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException)
        {
            // 旧修订或损坏的体检报告不能拖垮任务轮询：未标识数量按未知返回，卡片显示占位符。
            return null;
        }
    }
    // 上传入口：校验参数 → 保存原稿 → 幂等查重 → 建任务入库，返回排队中的任务视图。
    // 幂等键（idempotencyKey）让网络抖动后的重试不会生成两个任务：同键同文件返回原任务。
    public async Task<JobView> ImportAsync(Stream stream, string filename, string token, string idempotencyKey, CancellationToken ct, PreprocessingMode preprocessing = PreprocessingMode.None, RecognitionEngineKind engine = RecognitionEngineKind.Audiveris, MusicFontFamily musicFamily = MusicFontFamily.Auto)
    {
        // 先挡掉枚举范围外的值，避免脏参数进入后台。
        if (!Enum.IsDefined(preprocessing)) throw new RequestFailure(400, "invalid-preprocessing", "Choose None or Adaptive preprocessing.");
        if (!Enum.IsDefined(engine)) throw new RequestFailure(400, "invalid-engine", "Choose Audiveris or Copisteria recognition.");
        if (!Enum.IsDefined(musicFamily)) throw new RequestFailure(400, "invalid-music-family", "Choose Auto, Bravura, Leland, or Primus music font.");
        // 令牌只存哈希（SHA-256），数据库里不保留明文。
        var hash = ScoreAccess.TokenHash(token);
        // 幂等键长度限制 8~100：太短容易撞、太长没必要。
        if (idempotencyKey.Length is < 8 or > 100) throw new RequestFailure(400, "invalid-idempotency-key", "Supply Idempotency-Key (8..100 characters).");
        // 请求哈希把"令牌+幂等键"绑在一起，不同用户的同名键不会串。
        var requestHash = ScoreAccess.Hash(hash + ":" + idempotencyKey); var id = Guid.NewGuid();
        // 先把文件落盘再查重：查重需要内容哈希，而哈希要读完整个文件才算得出。
        var saved = await files.SaveSourceAsync(id, stream, filename, ct);
        var existing = await db.FindRequestAsync(requestHash, ct);
        // 同键同文件同参数：删掉刚存的多余副本，直接返回已有任务。
        if (existing is not null) { files.DiscardSource(id, saved.Extension); return Match(existing, saved.Hash, preprocessing, engine, musicFamily); }
        // 文件名只留最后一段并截到 200 字符，防止超长名字或路径片段进数据库。
        var job = new ScoreJob { Id = id, TokenHash = hash, RequestHash = requestHash, FileHash = saved.Hash, Extension = saved.Extension, Preprocessing = preprocessing, Engine = engine, MusicFamily = musicFamily, FileName = Path.GetFileName(filename)[..Math.Min(Path.GetFileName(filename).Length, 200)] };
        db.Add(job);
        // 两个并发上传可能同时通过查重：唯一索引报 duplicate-request 时，回退到已有任务。
        try { await db.SaveAsync(ct); }
        catch (RequestFailure e) when (e.Code == "duplicate-request")
        {
            db.Clear(); files.DiscardSource(id, saved.Extension);
            return Match((await db.FindRequestAsync(requestHash, ct))!, saved.Hash, preprocessing, engine, musicFamily);
        }
        return View(job);
    }
    // 幂等键命中但文件/预处理/引擎/字体族不一致：说明这个键被别的请求用过，返回 409，不能悄悄复用。
    private static JobView Match(ScoreJob job, string fileHash, PreprocessingMode preprocessing, RecognitionEngineKind engine, MusicFontFamily musicFamily) => job.FileHash == fileHash && job.Preprocessing == preprocessing && job.Engine == engine && job.MusicFamily == musicFamily ? View(job) : throw new RequestFailure(409, "idempotency-conflict", "This key already belongs to a different file, preprocessing mode, engine or music font.");
    // 查询任务状态；多页文档会把各页状态一起带回去。
    public async Task<JobView> GetAsync(Guid id, string token, CancellationToken ct) => await WithPages(await ScoreAccess.AuthorizeAsync(db, id, token, ct), ct);
    // 读取指定版本的完整谱面快照，前端据此渲染校对页。
    // 多页文档的父任务没有自己的谱面，必须先选具体一页，所以这里要求单页任务。
    public async Task<RevisionView> RevisionAsync(Guid id, int version, string token, CancellationToken ct)
    {
        // 先做令牌校验，再读缓存：缓存键不含令牌，不能绕过访问控制。
        var j = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        if (j.PageCount > 1) throw new RequestFailure(400, "select-page", "Select a page task to read its revisions.");
        if (revisionCache is not null && await revisionCache.GetAsync(id, version, ct) is { } cached) return cached;
        var r = await db.FindRevisionAsync(id, version, ct) ?? throw new RequestFailure(404, "revision-not-found", "Revision not found.");
        var view = new RevisionView(r.Version, r.State, ScoreJson.Read<ScoreSnapshot>(r.Snapshot), r.ErrorCode);
        // 只有 Ready 修订不可变；Queued/Processing/Failed 的状态仍会变化，不能写入长期缓存。
        if (revisionCache is not null && r.State == "Ready") await revisionCache.SetAsync(id, version, view, ct);
        return view;
    }
    // 保存人工校对：把音高、标注位置、单音样式、手工补录/删除应用到上一版快照，
    // 再用当前换算设置重算所有简谱数字，生成新修订交给后台重新渲染。
    public async Task<RevisionView> CorrectAsync(Guid id, string token, RevisionRequest request, CancellationToken ct)
    {
        var j = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        if (j.PageCount > 1) throw new RequestFailure(400, "select-page", "Select a page task before correcting.");
        // 只有识别完成且没在取消的任务才能校对，否则会改到马上被覆盖的数据。
        if (j.State != "Ready" || j.CancelRequested) throw new RequestFailure(409, "score-not-ready", "Wait for recognition before correcting.");
        // 乐观并发：前端带的是它看到的那一版，服务器已不是这版就让用户刷新重来。
        if (request.ExpectedRevision != j.CurrentRevision) throw new RequestFailure(409, "revision-conflict", "Reload the current revision before saving.");
        // 请求形状和换算设置校验在读取旧快照前完成，保持原有的失败顺序。
        RevisionRequestValidator.ValidateShape(request);
        // 取出上一版快照作为底稿；后面的修改都基于它，旧版数据不会被改动。
        var old = await db.FindRevisionAsync(id, j.CurrentRevision, ct) ?? throw new InvalidOperationException("Missing revision.");
        var snapshot = ScoreJson.Read<ScoreSnapshot>(old.Snapshot);
        // 依赖当前快照的引用和页面范围校验统一由校验器完成，并返回规范化后的修改集合。
        var validated = RevisionRequestValidator.Validate(request, snapshot);
        // 人工修改谱号时间轴：先标准化并标记真正变化的事件为 manual，再让识别引擎按统一
        // ClefTimeline/PitchResolver 重算音符；C# 只合并既有音符元数据和修订元数据，不写第二套音高公式。
        ClefTimeline? editedTimeline = null;
        ScoreSnapshot? recomputed = null;
        var nextVersion = j.CurrentRevision + 1;
        if (request.ClefTimeline is not null)
        {
            // 标准化提交的时间轴并标记真正变化的事件为 manual，再做人工编辑校验。
            editedTimeline = request.ClefTimeline.Normalize(snapshot.Width, snapshot.Height, snapshot.Interline)
                .MarkManualChanges(snapshot.ClefTimeline);
            if (recognition is null) throw new InvalidOperationException("Recognition engine is required to recompute clef timeline edits.");
            recomputed = await recognition.RecomputeClefAsync(id, nextVersion, j.Extension, editedTimeline, ct);
        }
        // 合并补录/删除、重算后继承旧元数据，再按本次请求重算简谱数字和谱面样式。
        var notes = ClefRevisionMerger.MergeNotes(snapshot, recomputed, validated, request.Numbering);
        // 整份谱的样式：请求没给就沿用上一版，再没有就用默认黑色。
        var style = request.AnnotationStyle ?? snapshot.AnnotationStyle ?? AnnotationStyle.Default;
        style.Validate();
        // 有谱号重算时以引擎返回的新快照为底稿（保留新的警告/门禁/时间轴），并记录修改前后时间轴与操作者；
        // 没有谱号时间轴时沿用旧快照，保持原路径不调用引擎。
        var updated = ClefRevisionMerger.ComposeSnapshot(snapshot, recomputed, editedTimeline, notes, request.Numbering, style, request.Operator);
        // 版本号加一后保存新修订；数据库行版本会拦住同时写入，冲突转成 409。
        j.CurrentRevision = nextVersion; j.UpdatedAt = DateTimeOffset.UtcNow;
        var r = new ScoreRevision { JobId = id, Version = j.CurrentRevision, Snapshot = ScoreJson.Write(updated) }; db.Add(r);
        try { await db.SaveAsync(ct); } catch (RequestFailure e) when (e.Status == 409) { throw new RequestFailure(409, "revision-conflict", "Another revision was saved. Reload before retrying."); }
        return new(r.Version, r.State, updated, null);
    }
    // 取消识别：排队中的直接标取消，正在跑的请求后台尽快停下。
    public async Task<JobView> CancelAsync(Guid id, string token, CancellationToken ct)
    {
        var j = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        if (j.PageCount > 1)
        {
            // 多页文档先汇总状态；已经结束的任务没有可取消的动作，返回 409。
            var view = await WithPages(j, ct);
            if (view.State is "Ready" or "Failed" or "Partial" or "Cancelled") throw new RequestFailure(409, "terminal-job", "No active recognition remains.");
            // 还没开始的页直接取消，正在跑的页只标记取消中，等后台收尾。
            foreach (var page in await db.FindPagesAsync(id, ct))
                if (page.State is "Queued" or "Processing" or "Cancelling") { page.CancelRequested = true; page.State = page.State == "Queued" ? "Cancelled" : "Cancelling"; page.UpdatedAt = DateTimeOffset.UtcNow; }
            j.CancelRequested = true; j.State = "Cancelling"; j.UpdatedAt = DateTimeOffset.UtcNow;
            await db.SaveAsync(ct); return await WithPages(j, ct);
        }
        // 单页任务同理：排队中的直接变已取消，处理中的转取消中。
        if (j.State is "Ready" or "Failed" or "Cancelled") throw new RequestFailure(409, "terminal-job", "Only queued or processing recognition jobs can be cancelled.");
        j.CancelRequested = true; j.State = j.State is "Processing" or "Cancelling" ? "Cancelling" : "Cancelled"; j.UpdatedAt = DateTimeOffset.UtcNow;
        await db.SaveAsync(ct); return View(j);
    }
    // 重试：把失败或已取消的任务重新放回队列；已经就绪的单页还可以"重新识别"。
    public async Task<JobView> RetryAsync(Guid id, string token, CancellationToken ct, RetryRequest? request = null)
    {
        var j = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        // 带选区时只重识别单页/子页的 Ready 修订；区域外音符由 Worker 合并时保留。
        if (request?.Region is { } region)
        {
            if (j.PageCount > 1) throw new RequestFailure(400, "select-page", "Select an individual page before recognizing a region.");
            if (j.State != "Ready" || j.CurrentRevision <= 0)
                throw new RequestFailure(409, "not-retryable", "Region recognition requires a ready page revision.");
            var current = await db.FindRevisionAsync(id, j.CurrentRevision, ct) ?? throw new RequestFailure(404, "revision-not-found", "Revision not found.");
            if (current.State is "Queued" or "Processing")
                throw new RequestFailure(409, "layout-in-progress", "Wait for the current revision layout to finish before recognizing this area again.");
            var page = ScoreJson.Read<ScoreSnapshot>(current.Snapshot);
            var rectangle = new Rect(region.X, region.Y, region.Width, region.Height);
            try { RegionMerge.ValidateRegion(page, rectangle); }
            catch (ArgumentException error) { throw new RequestFailure(400, "invalid-region", error.Message); }
            // 子页重识别也要避开父任务的整份导出，否则导出可能读到一半的页。
            if (j.ParentId is { } parentId)
            {
                var parent = await db.FindJobAsync(parentId, ct);
                var document = parent is { CurrentRevision: > 0 } ? await db.FindRevisionAsync(parentId, parent.CurrentRevision, ct) : null;
                if (document is { State: "Queued" or "Processing" })
                    throw new RequestFailure(409, "export-in-progress", "Wait for the full PDF export to finish before recognizing this area again.");
            }
            // 记录选区和基准修订；Worker 用基准快照合并，区域外的修改不会丢。
            j.RegionX = region.X; j.RegionY = region.Y; j.RegionWidth = region.Width; j.RegionHeight = region.Height;
            j.RegionBaseRevision = j.CurrentRevision;
            j.State = "Queued"; j.CancelRequested = false; j.BackgroundId = null; j.ErrorCode = null; j.ErrorMessage = null; j.UpdatedAt = DateTimeOffset.UtcNow;
            await db.SaveAsync(ct); return View(j);
        }
        if (j.PageCount > 1)
        {
            // 多页文档只重排失败/取消的页，已完成的页保持不动，避免白白重跑。
            var pages = await db.FindPagesAsync(id, ct);
            // 没有可重试的页就返回 409，不让用户点了按钮却什么都没发生。
            var retryable = pages.Where(p => p.State is "Failed" or "Cancelled").ToArray();
            if (retryable.Length == 0) throw new RequestFailure(409, "not-retryable", "No failed or cancelled page can be retried.");
            foreach (var page in retryable) { page.State = "Queued"; page.CancelRequested = false; page.BackgroundId = null; page.ErrorCode = null; page.ErrorMessage = null; page.UpdatedAt = DateTimeOffset.UtcNow; }
            j.State = "Processing"; j.CancelRequested = false; j.UpdatedAt = DateTimeOffset.UtcNow;
            await db.SaveAsync(ct); return await WithPages(j, ct);
        }
        // Ready 表示用户想换参数再识别一次，要先确认不会覆盖正在进行的渲染或导出。
        var reRecognize = j.State == "Ready";
        if (j.State is not ("Failed" or "Cancelled" or "Ready")) throw new RequestFailure(409, "not-retryable", "Only failed, cancelled or ready pages can be recognized again.");
        if (reRecognize && j.CurrentRevision > 0)
        {
            // 当前修订若还在后台渲染，先等它结束，否则重新识别会让渲染结果过期。
            var current = await db.FindRevisionAsync(id, j.CurrentRevision, ct);
            if (current is { State: "Queued" or "Processing" })
                throw new RequestFailure(409, "layout-in-progress", "Wait for the current revision layout to finish before recognizing this page again.");
            // 单页若属于整份文档，还要确认整份导出没在进行，避免导出读到一半的页。
            if (j.ParentId is { } parentId)
            {
                var parent = await db.FindJobAsync(parentId, ct);
                var document = parent is { CurrentRevision: > 0 } ? await db.FindRevisionAsync(parentId, parent.CurrentRevision, ct) : null;
                if (document is { State: "Queued" or "Processing" })
                    throw new RequestFailure(409, "export-in-progress", "Wait for the full PDF export to finish before recognizing this page again.");
            }
        }
        // 普通重试/重新识别必须清掉上一次的选区，避免 Worker 误走区域合并。
        j.RegionX = null; j.RegionY = null; j.RegionWidth = null; j.RegionHeight = null; j.RegionBaseRevision = null;
        // 重置成干净的排队状态：清掉后台号、错误码和取消标记。
        j.State = "Queued"; j.CancelRequested = false; j.BackgroundId = null; j.ErrorCode = null; j.ErrorMessage = null; j.UpdatedAt = DateTimeOffset.UtcNow;
        await db.SaveAsync(ct); return View(j);
    }
    // 下载入口：按名字返回文件位置和类型，API 层再把它读成 HTTP 响应。
    // 允许的名字是白名单：source、score.mxl、annotated.pdf、annotations.json、metrics.json。
    public async Task<StoredFile> ArtifactAsync(Guid id, int? version, string name, string token, CancellationToken ct)
    {
        var j = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        // 原稿永远可下：路径由存储层拼出，按扩展名给 MIME 类型。
        if (name == "source") return new(Path.Combine(files.JobDirectory(id), "source" + j.Extension), j.Extension == ".pdf" ? "application/pdf" : j.Extension == ".png" ? "image/png" : "image/jpeg", "source" + j.Extension);
        // MusicXML 是引擎原始产物，只有识别成功且是单页时才有。
        if (name == "score.mxl")
        {
            if (j.PageCount > 1) throw new RequestFailure(409, "page-required", "Select an individual page for MusicXML preview.");
            if (j.State != "Ready") throw new RequestFailure(409, "recognition-not-ready", "MusicXML is available after successful recognition.");
            // 人工修改谱号后引擎会为对应修订写出 score-{version}.mxl；后续只改位置/样式的修订不会重写 MusicXML，
            // 因此从当前修订向前找最近一份已生成的谱号重算产物，找不到才回退到原始识别结果。
            var directory = files.JobDirectory(id);
            string? path = null;
            for (var revisionVersion = j.CurrentRevision; revisionVersion >= 1; revisionVersion--)
            {
                var candidate = Path.Combine(directory, $"score-{revisionVersion}.mxl");
                if (File.Exists(candidate)) { path = candidate; break; }
            }
            path ??= Path.Combine(directory, "raw", "score.mxl");
            if (!File.Exists(path)) throw new RequestFailure(409, "recognition-not-ready", "MusicXML is available after successful recognition.");
            return new(path, "application/vnd.recordare.musicxml", $"score-{id}.mxl");
        }
        // 其余产物跟着修订走：可指定版本，且该版本必须渲染完成。
        if (name is not ("annotated.pdf" or "annotations.json" or "metrics.json")) throw new RequestFailure(404, "not-found", "Artifact not found.");
        var r = await db.FindRevisionAsync(id, version ?? j.CurrentRevision, ct) ?? throw new RequestFailure(404, "revision-not-found", "Revision not found.");
        if (r.State != "Ready") throw new RequestFailure(409, "artifact-not-ready", "The requested revision artifact is not ready.");
        return new(Path.Combine(files.JobDirectory(id), "revisions", r.Version.ToString(), name), name.EndsWith("pdf") ? "application/pdf" : "application/json", $"score-{id}-r{r.Version}-{name}");
    }
    // 整份导出：要求每页都识别完成且当前修订已导出，然后创建一份"页清单"修订。
    // 合并脚本按清单顺序把各页标注 PDF 拼回整份；清单也存成修订，方便追溯和查进度。
    public async Task<DocumentExportView> ExportAsync(Guid id, string token, CancellationToken ct)
    {
        var job = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        // 单页没有"整份"概念，让前端走单页修订下载接口。
        if (job.PageCount <= 1) throw new RequestFailure(400, "single-page-export", "Use the page revision download for a single page.");
        var pages = await db.PageViewsAsync(id, ct);
        // 任何一页没就绪就拒绝：缺页的合并结果没有意义。
        if (pages.Length != job.PageCount || pages.Any(p => p.State != "Ready" || p.ExportState != "Ready"))
            throw new RequestFailure(409, "pages-not-ready", "Every page must be recognized and its current revision exported before exporting the document.");
        // 清单只记页码、页任务 ID 和修订号，合并时靠它们去各页目录取文件。
        var snapshot = new DocumentExportSnapshot(pages.Select(p => new DocumentPageRef(p.Number, p.Id, p.CurrentRevision)).ToArray());
        var json = ScoreJson.Write(snapshot);
        var previous = await db.FindRevisionAsync(id, job.CurrentRevision, ct);
        // 清单和上一版完全相同且没失败：直接复用上一版，避免重复点导出生成一堆相同修订。
        if (previous is not null && previous.Snapshot == json && previous.State != "Failed")
            return new(previous.Version, previous.State, snapshot.Pages, previous.ErrorCode);
        // 新版本入库后由后台调度器接手合并；这里先返回排队中的状态。
        job.CurrentRevision++; job.UpdatedAt = DateTimeOffset.UtcNow;
        var revision = new ScoreRevision { JobId = id, Version = job.CurrentRevision, Snapshot = json };
        db.Add(revision); await db.SaveAsync(ct);
        return new(revision.Version, revision.State, snapshot.Pages, null);
    }
    // 按版本查询整份导出的进度和页清单。
    public async Task<DocumentExportView> ExportStatusAsync(Guid id, int version, string token, CancellationToken ct)
    {
        var job = await ScoreAccess.AuthorizeAsync(db, id, token, ct);
        if (job.PageCount <= 1) throw new RequestFailure(400, "single-page-export", "This score is a single page.");
        var revision = await db.FindRevisionAsync(id, version, ct) ?? throw new RequestFailure(404, "not-found", "Export not found.");
        return new(revision.Version, revision.State, ScoreJson.Read<DocumentExportSnapshot>(revision.Snapshot).Pages, revision.ErrorCode);
    }
}
