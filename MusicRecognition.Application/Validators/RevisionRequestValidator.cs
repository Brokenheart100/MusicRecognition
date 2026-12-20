using MusicRecognition.Application.Commands;
using MusicRecognition.Domain.ValueObjects;

namespace MusicRecognition.Application.Validators;

// 校对修订请求校验：读取旧快照前只校验请求形状和换算设置，读取后再校验引用、页面范围和手工音符规则。
// 校验通过后返回规范化的修改集合，供 ScoreService 合并快照时直接使用。
public sealed record ValidatedRevisionRequest(
    IReadOnlyDictionary<Guid, Pitch> Corrections,
    IReadOnlyDictionary<Guid, AnnotationPlacement> Placements,
    IReadOnlyDictionary<Guid, AnnotationStyle?> StyleChanges,
    NoteAddition[] Additions,
    HashSet<Guid> Removals);

public static class RevisionRequestValidator
{
    public static void ValidateShape(RevisionRequest request)
    {
        // 防御性校验：缺字段或一次改超过 1 万个音，说明请求异常。
        if (request.Numbering is null || request.Corrections is null || request.Corrections.Length > 10000) throw new ArgumentException("Missing or excessive corrections.");
        // 换算设置本身也要合法（调号范围、Movable Do 的起始调等）。
        request.Numbering.Validate();
    }

    public static ValidatedRevisionRequest Validate(RevisionRequest request, ScoreSnapshot snapshot)
    {
        // 每个音只能改一次且必须属于这份谱，防止前端传错 ID 改到别的乐谱。
        if (request.Corrections.Any(c => c is null || c.Pitch is null) || request.Corrections.Select(c => c.NoteId).Distinct().Count() != request.Corrections.Length ||
           request.Corrections.Any(c => !snapshot.Notes.Any(n => n.Id == c.NoteId))) throw new ArgumentException("Corrections contain duplicate or unknown note IDs.");
        var changes = request.Corrections.ToDictionary(c => c.NoteId, c => c.Pitch);
        // 位置同样要求不重复、属于本谱；坐标越界在后面逐个 Validate。
        var placements = request.Placements ?? [];
        if (placements.Length > 10000 || placements.Any(c => c is null || c.Placement is null) ||
            placements.Select(c => c.NoteId).Distinct().Count() != placements.Length ||
            placements.Any(c => !snapshot.Notes.Any(n => n.Id == c.NoteId)))
            throw new ArgumentException("Placements contain duplicate or unknown note IDs.");
        // 标注位置必须落在识别图像素范围内，防止标到页面外。
        foreach (var change in placements) change.Placement.Validate(snapshot.Width, snapshot.Height);
        var positions = placements.ToDictionary(c => c.NoteId, c => c.Placement);
        // 样式修改也要求音符存在且不重复；null 表示恢复整份谱的默认样式。
        var styles = request.StyleChanges ?? [];
        if (styles.Length > 10000 || styles.Any(c => c is null) ||
            styles.Select(c => c.NoteId).Distinct().Count() != styles.Length ||
            styles.Any(c => !snapshot.Notes.Any(n => n.Id == c.NoteId)))
            throw new ArgumentException("Style changes contain duplicate or unknown note IDs.");
        foreach (var change in styles) change.Style?.Validate();
        var overrides = styles.ToDictionary(c => c.NoteId, c => c.Style);
        // 手工补录的音符由客户端生成 Id；最多 1000 个，Id 不能为空、不能和已有音符重复。
        // 补录用于引擎漏识别的音，用户点出位置后由服务端补进快照。
        var additions = request.AddedNotes ?? [];
        if (additions.Length > 1000 || additions.Any(a => a is null || a.Pitch is null || a.Bounds is null) ||
            additions.Select(a => a.Id).Distinct().Count() != additions.Length ||
            additions.Any(a => a.Id == Guid.Empty || snapshot.Notes.Any(n => n.Id == a.Id)))
            throw new ArgumentException("Added notes contain duplicate or existing IDs.");
        // 每条补录都要有合法的谱表/声部编号，以及落在页面内的正矩形。
        foreach (var addition in additions)
        {
            if (addition.Measure < 1 || addition.Part < 1 || addition.Staff < 1 || addition.Voice < 0 || addition.System < 1)
                throw new ArgumentException("Added notes require positive measure, part, staff and system, and a non-negative voice.");
            var bounds = addition.Bounds;
            if (!double.IsFinite(bounds.X) || !double.IsFinite(bounds.Y) || !double.IsFinite(bounds.Width) || !double.IsFinite(bounds.Height) ||
                bounds.Width <= 0 || bounds.Height <= 0 || bounds.X < 0 || bounds.Y < 0 ||
                bounds.X + bounds.Width > snapshot.Width || bounds.Y + bounds.Height > snapshot.Height)
                throw new ArgumentException("Added note bounds must be a positive rectangle inside the page.");
            addition.Placement?.Validate(snapshot.Width, snapshot.Height);
            addition.Style?.Validate();
        }
        // 只允许删除手工补录的音符：引擎识别出的音只能改音高或隐藏，不能直接删。
        var removals = request.RemovedNoteIds ?? [];
        if (removals.Length > 1000 || removals.Distinct().Count() != removals.Length ||
            removals.Any(noteId => snapshot.Notes.All(n => n.Id != noteId)))
            throw new ArgumentException("Removed note IDs contain duplicates or unknown notes.");
        if (removals.Any(noteId => snapshot.Notes.Any(n => n.Id == noteId && !n.Manual)))
            throw new ArgumentException("Only manually added notes can be removed.");
        // 同一次保存里不能又加又删同一个音符，避免结果依赖执行顺序。
        if (additions.Any(a => removals.Contains(a.Id)))
            throw new ArgumentException("A note cannot be added and removed in the same revision.");
        return new(changes, positions, overrides, additions, removals.ToHashSet());
    }
}
