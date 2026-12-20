using System.Globalization;
using System.Text.Json;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;

namespace MusicRecognition.Infrastructure.Recognition;

// 把识别/重算得到的 notes JSON 映射成领域快照的纯函数：读取警告、谱号时间轴和门禁结果，跳过带 skipLabel 的音符。
// 普通识别和人工谱号重算共用这一条解析路径，避免两套字段读取规则漂移；这里不启动进程、不访问文件。
public static class RecognitionSnapshotJson
{
    // 把识别/重算得到的 notes JSON 映射成领域快照：跳过带 skipLabel 的音符，读取警告、谱号时间轴和门禁结果。
    // 普通识别和人工谱号重算共用这一条解析路径，避免两套字段读取规则漂移。
    public static ScoreSnapshot ParseSnapshot(JsonElement root, ClefTimeline? fallbackTimeline = null)
    {
        var notes = ParseNotes(root);
        var warnings = root.TryGetProperty("warnings", out var warningElement) && warningElement.ValueKind == JsonValueKind.Array
            ? warningElement.EnumerateArray().Select(v => v.GetString() ?? string.Empty).ToArray()
            : [];
        var timeline = root.TryGetProperty("clefTimeline", out var timelineElement) && timelineElement.ValueKind == JsonValueKind.Object
            ? ParseClefTimeline(timelineElement, fallbackTimeline)
            : fallbackTimeline;
        var review = root.TryGetProperty("clefReview", out var reviewElement) && reviewElement.ValueKind == JsonValueKind.Object
            ? ParseClefReview(reviewElement)
            : null;
        // 新识别/重算快照不带上次修订的 ClefChange；只有在 ScoreService 保存修订时才会写入修改前后记录。
        return new ScoreSnapshot(root.GetProperty("width").GetInt32(), root.GetProperty("height").GetInt32(), root.GetProperty("interline").GetInt32(),
            root.GetProperty("engine").GetString()!, NumberingOptions.FixedC, notes, warnings, AnnotationStyle.Default, timeline, review);
    }

    // 逐条把 JSON 音符转成 Note：音高、坐标、所属小节/声部组/五线谱/声部。
    // 谱号不确定段落的音符仍留在 raw 中参与音高对账，但不进入校对快照，也不生成简谱标注；
    // 人工修正谱号后 Python 重算会去掉这些音符的 skipLabel，下一次解析时它们就会回到快照里。
    private static Note[] ParseNotes(JsonElement root) =>
        root.GetProperty("notes").EnumerateArray()
            .Where(n => !(n.TryGetProperty("skipLabel", out var skipLabel) && skipLabel.ValueKind == JsonValueKind.True))
            .Select(n =>
            {
                // Pitch = 音名 + 升降号（alter）+ 八度，是乐理层认识的音高表示。
                var pitch = new Pitch(Enum.Parse<Step>(n.GetProperty("step").GetString()!), n.GetProperty("alter").GetInt32(), n.GetProperty("octave").GetInt32());
                // bounds 是音符在原图上的外接矩形（x、y、宽、高）。
                var b = n.GetProperty("bounds").EnumerateArray().Select(v => v.GetDouble()).ToArray();
                // 顺带算出简谱数字（label）；默认按 C 调（FixedC）换算。
                var chordId = n.TryGetProperty("chordId", out var chord) && chord.ValueKind == JsonValueKind.Number ? chord.GetInt32() : (int?)null;
                var staffInPart = n.TryGetProperty("staffInPart", out var part) && part.ValueKind == JsonValueKind.Number ? part.GetInt32() : 0;
                return new Note(Guid.NewGuid(), n.GetProperty("interId").GetInt32(), n.GetProperty("measure").GetInt32(), n.GetProperty("part").GetInt32(),
                    n.GetProperty("staff").GetInt32(), n.GetProperty("voice").GetInt32(), pitch, new(b[0], b[1], b[2], b[3]), Numbering.Convert(pitch, n.GetProperty("measure").GetInt32(), NumberingOptions.FixedC),
                    // system 是原始谱表组编号；chordId/staffInPart 供区域重识别后的自动排版和音高对账。
                    System: n.TryGetProperty("system", out var system) && system.ValueKind == JsonValueKind.Number ? system.GetInt32() : null,
                    ChordId: chordId, StaffInPart: staffInPart);
            }).ToArray();

    // 把 Python clefTimeline JSON 映射成领域 ClefTimeline。事件缺少 id 时优先从 fallbackTimeline 里按谱表和位置找回，
    // 找不到则生成确定性的 staff+序号 id；这里不做人工编辑校验，自动结果里的未知谱号/候选仍需原样交给工作台显示。
    private static ClefTimeline? ParseClefTimeline(JsonElement element, ClefTimeline? fallback)
    {
        if (!element.TryGetProperty("staves", out var stavesElement) || stavesElement.ValueKind != JsonValueKind.Array) return fallback;
        var schemaVersion = Int(element, "schemaVersion") ?? fallback?.SchemaVersion ?? 1;
        var ruleVersion = Int(element, "ruleVersion") ?? fallback?.RuleVersion ?? 1;
        var interline = Number(element, "interline") ?? fallback?.Interline ?? 0;
        var usedIds = new HashSet<string>(StringComparer.Ordinal);
        var staves = new List<ClefStaffTimeline>();
        foreach (var staffElement in stavesElement.EnumerateArray())
        {
            if (staffElement.ValueKind != JsonValueKind.Object) continue;
            var system = Int(staffElement, "system") ?? 0;
            var staff = Int(staffElement, "staff") ?? 0;
            var staffInPart = Int(staffElement, "staffInPart") ?? 0;
            var centerY = Number(staffElement, "centerY");
            var fallbackStaff = fallback?.Staves?.FirstOrDefault(s => s.System == system && s.Staff == staff && s.StaffInPart == staffInPart);
            ClefEvent[] fallbackEvents = fallbackStaff?.Events ?? [];
            var fallbackUsed = new HashSet<int>();
            var events = new List<ClefEvent>();
            var eventIndex = 0;
            if (staffElement.TryGetProperty("events", out var eventsElement) && eventsElement.ValueKind == JsonValueKind.Array)
            {
                foreach (var eventElement in eventsElement.EnumerateArray())
                {
                    if (eventElement.ValueKind != JsonValueKind.Object) { eventIndex++; continue; }
                    var x = Number(eventElement, "x") ?? 0;
                    var kind = Text(eventElement, "kind") ?? "unknown";
                    var size = Text(eventElement, "size") ?? "normal";
                    var courtesy = Flag(eventElement, "courtesy") ?? false;
                    var active = Flag(eventElement, "active") ?? !courtesy;
                    var source = Text(eventElement, "source") ?? "unknown";
                    var confidence = Number(eventElement, "confidence") ?? 0;
                    var measure = Int(eventElement, "measure");
                    double[] bbox = Box(eventElement) ?? [x, 0d, 0d, 0d];
                    string? id = Text(eventElement, "id");
                    if (string.IsNullOrWhiteSpace(id))
                    {
                        // Python 时间轴事件不强制携带稳定 id；从输入时间轴里按谱表、x 和种类找回原 id。
                        for (var i = 0; i < fallbackEvents.Length; i++)
                        {
                            if (fallbackUsed.Contains(i)) continue;
                            var candidate = fallbackEvents[i];
                            if (candidate.X.Equals(x) && string.Equals(candidate.Kind, kind, StringComparison.OrdinalIgnoreCase) && string.Equals(candidate.Size, size, StringComparison.OrdinalIgnoreCase))
                            {
                                id = candidate.Id;
                                fallbackUsed.Add(i);
                                break;
                            }
                        }
                    }
                    id = id?.Trim();
                    if (string.IsNullOrEmpty(id) || usedIds.Contains(id))
                    {
                        var prefix = $"s{system}-{staff}-e{eventIndex}";
                        var unique = prefix;
                        var suffix = 1;
                        while (usedIds.Contains(unique)) unique = $"{prefix}-{suffix++}";
                        id = unique;
                    }
                    usedIds.Add(id);
                    events.Add(new ClefEvent(id, x, kind, size, courtesy, active, source, confidence, bbox, measure));
                    eventIndex++;
                }
            }
            staves.Add(new ClefStaffTimeline(system, staff, staffInPart, events.ToArray(), centerY));
        }
        return new ClefTimeline(schemaVersion, ruleVersion, interline, staves.ToArray());
    }

    // 把 Python clefReview JSON 映射成领域 ClefReview；数组/可选字段缺失时用空值兜底，保证接口返回形状稳定。
    private static ClefReview ParseClefReview(JsonElement element)
    {
        var reasons = Issues(element, "reasons");
        var pending = Candidates(element, "pendingCandidates");
        ClefResolution resolution = new();
        if (element.TryGetProperty("resolution", out var resolutionElement) && resolutionElement.ValueKind == JsonValueKind.Object)
            resolution = new ClefResolution(Int(resolutionElement, "resolved") ?? 0, Int(resolutionElement, "changed") ?? 0, Int(resolutionElement, "unresolved") ?? 0);
        return new ClefReview(Int(element, "schemaVersion") ?? 1, Text(element, "status") ?? "pass", reasons, pending, resolution, Int(element, "diagnosticCount") ?? 0);
    }

    private static ClefIssue[] Issues(JsonElement parent, string name)
    {
        if (!parent.TryGetProperty(name, out var array) || array.ValueKind != JsonValueKind.Array) return [];
        var issues = new List<ClefIssue>();
        foreach (var item in array.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            issues.Add(new ClefIssue(Text(item, "code") ?? "unknown", Int(item, "staff"), Int(item, "staffInPart"), Int(item, "measure"), Number(item, "x"),
                Text(item, "kind"), Text(item, "source"), Int(item, "skipped"), Text(item, "detail")));
        }
        return issues.ToArray();
    }

    private static ClefCandidate[] Candidates(JsonElement parent, string name)
    {
        if (!parent.TryGetProperty(name, out var array) || array.ValueKind != JsonValueKind.Array) return [];
        var candidates = new List<ClefCandidate>();
        foreach (var item in array.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            candidates.Add(new ClefCandidate(Int(item, "measure"), Int(item, "staff"), Int(item, "staffInPart"), Text(item, "kind"), Number(item, "score"),
                Number(item, "x"), Number(item, "y"), Number(item, "w"), Number(item, "h"), Flag(item, "confirmed") ?? false, Number(item, "confidence") ?? 0, Int(item, "skipped") ?? 0));
        }
        return candidates.ToArray();
    }

    private static double[]? Box(JsonElement element)
    {
        if (!element.TryGetProperty("bbox", out var value) || value.ValueKind != JsonValueKind.Array) return null;
        var values = new List<double>();
        foreach (var item in value.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Number || !item.TryGetDouble(out var number)) return null;
            values.Add(number);
        }
        return values.Count == 4 ? values.ToArray() : null;
    }

    private static int? Int(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out var number) ? number : null;

    private static double? Number(JsonElement element, string name)
    {
        if (!element.TryGetProperty(name, out var value)) return null;
        if (value.ValueKind == JsonValueKind.Number && value.TryGetDouble(out var number)) return number;
        if (value.ValueKind == JsonValueKind.String && double.TryParse(value.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed)) return parsed;
        return null;
    }

    private static string? Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static bool? Flag(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind is JsonValueKind.True or JsonValueKind.False ? value.GetBoolean() : null;
}
