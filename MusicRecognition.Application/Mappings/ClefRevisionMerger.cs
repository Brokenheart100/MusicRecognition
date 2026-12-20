using MusicRecognition.Application.Validators;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;

namespace MusicRecognition.Application.Mappings;

// 保存校对修订时的快照合并：分配手工音符负数编号、按 InterId 继承重算后音符的旧元数据，
// 并组合带 ClefChange 的新快照。
public static class ClefRevisionMerger
{
    // 合并补录/删除和本次修改：有重算结果时以新快照音符为底稿并继承旧修订的 Id/位置/样式/人工标记，
    // 旧的手工补录音符不在引擎输出里，需要原样并入新快照，随后仍按本次请求的删除集合处理。
    public static Note[] MergeNotes(ScoreSnapshot snapshot, ScoreSnapshot? recomputed, ValidatedRevisionRequest request, NumberingOptions numbering)
    {
        // 补录音符的编号从现有最小 InterId 继续往下减，负数保证永远不和引擎编号冲突。
        // Manual notes get negative InterIds so they can never collide with engine output in labels.json.
        var nextInterId = snapshot.Notes.Length == 0 ? 0 : Math.Min(0, snapshot.Notes.Min(n => n.InterId));
        // 补录音符的简谱数字按请求里的换算设置算好，再存进快照。
        var addedNotes = new List<Note>(request.Additions.Length);
        foreach (var addition in request.Additions)
        {
            if (nextInterId == int.MinValue) throw new ArgumentException("No internal note IDs remain.");
            nextInterId--;
            addedNotes.Add(new Note(addition.Id, nextInterId, addition.Measure, addition.Part, addition.Staff, addition.Voice,
                addition.Pitch, addition.Bounds, Numbering.Convert(addition.Pitch, addition.Measure, numbering),
                addition.Placement, addition.Style, addition.System, true));
        }
        // 重算后按 InterId 继承旧修订里的音符 Id、标注位置、样式和人工/区域标记。
        Note[] baseNotes;
        if (recomputed is not null)
        {
            var oldByInterId = snapshot.Notes.GroupBy(n => n.InterId).ToDictionary(g => g.Key, g => g.First());
            var recomputedInterIds = recomputed.Notes.Select(n => n.InterId).ToHashSet();
            var merged = recomputed.Notes.Select(n => oldByInterId.TryGetValue(n.InterId, out var oldNote)
                ? n with { Id = oldNote.Id, Placement = oldNote.Placement, Style = oldNote.Style, Manual = oldNote.Manual, RegionRecognized = oldNote.RegionRecognized }
                : n).ToList();
            merged.AddRange(snapshot.Notes.Where(n => n.Manual && !recomputedInterIds.Contains(n.InterId)));
            baseNotes = merged.ToArray();
        }
        else baseNotes = snapshot.Notes;
        // 先按删除集合过滤音符，再追加补录音符，顺序就是新快照里的音符顺序。
        var removed = request.Removals;
        // 逐音应用修改：有纠正用新音高重算简谱，有位置/样式用新值，否则保持原样。
        return baseNotes.Where(n => !removed.Contains(n.Id)).Select(n =>
        {
            var pitch = request.Corrections.GetValueOrDefault(n.Id, n.Pitch);
            return n with
            {
                Pitch = pitch,
                Label = Numbering.Convert(pitch, n.Measure, numbering),
                Placement = request.Placements.TryGetValue(n.Id, out var position) ? position : n.Placement,
                Style = request.StyleChanges.TryGetValue(n.Id, out var noteStyle) ? noteStyle : n.Style,
            };
        }).Concat(addedNotes).ToArray();
    }

    // 组合保存的新快照：有谱号重算时以引擎返回的新快照为底稿（保留新的警告/门禁/时间轴），
    // 同时记录修改前后的谱号时间轴与操作者，旧修订本身不做任何修改。
    public static ScoreSnapshot ComposeSnapshot(ScoreSnapshot snapshot, ScoreSnapshot? recomputed, ClefTimeline? editedTimeline,
        Note[] notes, NumberingOptions numbering, AnnotationStyle style, string? operatorName)
    {
        if (recomputed is not null && editedTimeline is not null)
        {
            var afterTimeline = recomputed.ClefTimeline ?? editedTimeline;
            var resolvedOperator = string.IsNullOrWhiteSpace(operatorName) ? "local-user" : operatorName.Trim();
            return recomputed with
            {
                Numbering = numbering,
                Notes = notes,
                AnnotationStyle = style,
                ClefTimeline = afterTimeline,
                ClefChange = new ClefChange(snapshot.ClefTimeline, afterTimeline, resolvedOperator, DateTimeOffset.UtcNow),
            };
        }
        // 没有谱号重算时沿用旧快照，只更新编号设置、音符和样式。
        return snapshot with { Numbering = numbering, Notes = notes, AnnotationStyle = style };
    }
}
