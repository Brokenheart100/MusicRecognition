using System.Globalization;

namespace MusicRecognition.Domain.ValueObjects;

// 谱号事件（clef event）：某个谱表上一枚谱号在页面横向坐标 x 处的位置和证据。
// 非 courtesy 且 active 的事件从自身 x 生效到下一个生效事件之前；courtesy 只提示下一行，不参与当前行音高。
// Id 是前端选择和修订对比用的稳定标识；Measure 是可选的小节号，仅用于诊断。
public sealed record ClefEvent(string Id, double X, string Kind, string Size, bool Courtesy, bool Active,
    string Source, double Confidence, double[] Bbox, int? Measure = null);

// 单条谱表的时间轴：system/staff 是引擎编号，staffInPart 是谱表在声部里的序号；centerY 是可选谱表中心纵坐标。
public sealed record ClefStaffTimeline(int System, int Staff, int StaffInPart, ClefEvent[] Events, double? CenterY = null);

// 一首谱面的谱号时间轴：staves 覆盖每个有音符的谱表，事件按 x 升序排列。
// 人工编辑后通过 Validate/Normalize 校验，再交给统一 PitchResolver 重算音高；C# 不在这里计算音高公式。
public sealed record ClefTimeline(int SchemaVersion, int RuleVersion, double Interline, ClefStaffTimeline[] Staves)
{
    // 人工修改过的事件统一使用这个来源和满置信度，方便界面和诊断区分自动证据。
    public const string ManualSource = "manual";
    private const string DefaultSize = "normal";
    private static readonly HashSet<string> SupportedKinds = new(["treble", "bass", "alto", "tenor"], StringComparer.Ordinal);
    private static readonly HashSet<string> SupportedSizes = new(["normal", "small"], StringComparer.Ordinal);

    // 校验一份（通常已经规范化的）时间轴：谱表引用、支持的种类和大小、courtesy 不生效、事件排序、
    // x 在页面内、同谱表活跃事件距离 0.8 行距内不冲突、事件 x 和 id 唯一。
    // 注意：这里只校验谱号图数据本身，音高重算由 Python 的统一 ClefTimeline/PitchResolver 完成。
    public void Validate(int pageWidth, int pageHeight, double? fallbackInterline = null)
    {
        if (pageWidth <= 0 || pageHeight <= 0) throw new ArgumentException("Clef timeline page dimensions must be positive.");
        var staves = Staves ?? throw new ArgumentException("Clef timeline requires staff entries.");
        var interline = EffectiveInterline(fallbackInterline);
        var ids = new HashSet<string>(StringComparer.Ordinal);
        var staffIds = new HashSet<int>();
        foreach (var staff in staves)
        {
            if (staff is null) throw new ArgumentException("Clef staff entries cannot be null.");
            if (staff.System <= 0 || staff.Staff <= 0 || staff.StaffInPart < 0)
                throw new ArgumentException("Clef staff entries require positive system and staff and a non-negative staffInPart.");
            if (!staffIds.Add(staff.Staff)) throw new ArgumentException($"Clef timeline contains duplicate staff {staff.Staff}.");
            if (staff.CenterY is { } centerY && !double.IsFinite(centerY)) throw new ArgumentException("Clef staff centerY must be finite.");
            var events = staff.Events ?? throw new ArgumentException($"Clef staff {staff.Staff} requires an event list.");
            var previousX = double.NegativeInfinity;
            var active = new List<ClefEvent>();
            foreach (var item in events)
            {
                if (item is null) throw new ArgumentException("Clef events cannot be null.");
                var id = item.Id?.Trim();
                if (string.IsNullOrEmpty(id)) throw new ArgumentException("Clef events require a non-empty ID.");
                if (!ids.Add(id)) throw new ArgumentException($"Clef event ID {id} is duplicated.");
                var kind = Token(item.Kind);
                if (kind is null || !SupportedKinds.Contains(kind)) throw new ArgumentException($"Unsupported clef kind {item.Kind}.");
                var size = Token(item.Size) ?? DefaultSize;
                if (!SupportedSizes.Contains(size)) throw new ArgumentException($"Unsupported clef size {item.Size}.");
                if (item.Courtesy && item.Active) throw new ArgumentException("Courtesy clef events must be inactive.");
                if (!double.IsFinite(item.X) || item.X < 0 || item.X >= pageWidth) throw new ArgumentException("Clef event x must be finite and inside the page.");
                if (item.X < previousX) throw new ArgumentException("Clef events must be sorted by x.");
                if (item.X == previousX) throw new ArgumentException("Clef events on the same staff must have unique x positions.");
                previousX = item.X;
                if (!double.IsFinite(item.Confidence)) throw new ArgumentException("Clef event confidence must be finite.");
                if (item.Active && !item.Courtesy) active.Add(item);
            }
            for (var i = 0; i < active.Count; i++)
                for (var j = i + 1; j < active.Count; j++)
                {
                    if (active[j].X - active[i].X > 0.8 * interline) break;
                    if (!string.Equals(Token(active[i].Kind), Token(active[j].Kind), StringComparison.Ordinal))
                        throw new ArgumentException($"Conflicting active clef events on staff {staff.Staff} within 0.8 interline.");
                }
        }
    }

    // 规范化人工提交的时间轴：统一大小写/默认值、courtesy 强制 inactive、修正无效 bbox、
    // 按 x 排序事件并按 system/staff 排序谱表，最后执行完整校验。
    public ClefTimeline Normalize(int pageWidth, int pageHeight, double? fallbackInterline = null)
    {
        var staves = Staves ?? throw new ArgumentException("Clef timeline requires staff entries.");
        var interline = EffectiveInterline(fallbackInterline);
        var normalizedStaves = new List<ClefStaffTimeline>(staves.Length);
        foreach (var staff in staves)
        {
            if (staff is null) throw new ArgumentException("Clef staff entries cannot be null.");
            var events = (staff.Events ?? []).Select(item =>
            {
                if (item is null) throw new ArgumentException("Clef events cannot be null.");
                double[] bbox = item.Bbox is { Length: 4 } box && box.All(double.IsFinite) ? [.. box] : [item.X, 0d, 0d, 0d];
                return item with
                {
                    Id = item.Id?.Trim() ?? string.Empty,
                    Kind = Token(item.Kind) ?? string.Empty,
                    Size = Token(item.Size) ?? DefaultSize,
                    Courtesy = item.Courtesy,
                    Active = item.Courtesy ? false : item.Active,
                    Source = Token(item.Source) ?? "unknown",
                    Confidence = double.IsFinite(item.Confidence) ? item.Confidence : 0,
                    Bbox = bbox,
                };
            }).OrderBy(item => item.X).ThenBy(item => item.Id, StringComparer.Ordinal).ToArray();
            normalizedStaves.Add(staff with
            {
                Events = events,
                CenterY = staff.CenterY is { } centerY && double.IsFinite(centerY) ? centerY : null,
            });
        }
        var normalized = this with
        {
            SchemaVersion = SchemaVersion > 0 ? SchemaVersion : 1,
            RuleVersion = RuleVersion > 0 ? RuleVersion : 1,
            Interline = interline,
            Staves = normalizedStaves.OrderBy(s => s.System).ThenBy(s => s.Staff).ThenBy(s => s.StaffInPart).ToArray(),
        };
        normalized.Validate(pageWidth, pageHeight, interline);
        return normalized;
    }

    // 比较修改前后的时间轴是否语义一致：按谱表和事件 id 匹配，忽略证据字段 source/confidence/bbox。
    public bool ContentEquals(ClefTimeline? other)
    {
        if (other is null || Staves is null || other.Staves is null || Staves.Length != other.Staves.Length) return false;
        var otherByStaff = other.Staves.Where(s => s is not null).GroupBy(s => (s.System, s.Staff, s.StaffInPart)).ToDictionary(g => g.Key, g => g.First());
        foreach (var staff in Staves)
        {
            if (staff is null || !otherByStaff.TryGetValue((staff.System, staff.Staff, staff.StaffInPart), out var otherStaff)) return false;
            var events = staff.Events ?? [];
            var otherEvents = otherStaff.Events ?? [];
            if (events.Length != otherEvents.Length) return false;
            var otherById = otherEvents.Where(e => e is not null).GroupBy(e => e.Id?.Trim() ?? string.Empty).ToDictionary(g => g.Key, g => g.First());
            foreach (var item in events)
            {
                if (item is null || !otherById.TryGetValue(item.Id?.Trim() ?? string.Empty, out var otherEvent)) return false;
                if (!SameContent(item, otherEvent)) return false;
            }
        }
        return true;
    }

    // 找出相对修改前新增或内容变化的事件，供诊断和测试使用。
    public IReadOnlyList<ClefEvent> ChangedEvents(ClefTimeline? before)
    {
        var previousById = EventIndex(before);
        var changed = new List<ClefEvent>();
        foreach (var staff in Staves ?? [])
        {
            if (staff?.Events is null) continue;
            foreach (var item in staff.Events)
            {
                if (item is null) continue;
                var key = (staff.System, staff.Staff, staff.StaffInPart, item.Id?.Trim() ?? string.Empty);
                if (!previousById.TryGetValue(key, out var previous) || !SameContent(previous, item)) changed.Add(item);
            }
        }
        return changed;
    }

    // 对修改前后做差异比较：内容变化或新增的事件标记为 source=manual、confidence=1；
    // 未变化事件保留修改前的来源和置信度。修改前为空时全部视为人工新增。
    public ClefTimeline MarkManualChanges(ClefTimeline? before)
    {
        var previousById = EventIndex(before);
        var staves = new List<ClefStaffTimeline>();
        foreach (var staff in Staves ?? [])
        {
            if (staff is null) continue;
            var events = new List<ClefEvent>();
            foreach (var item in staff.Events ?? [])
            {
                if (item is null) continue;
                var key = (staff.System, staff.Staff, staff.StaffInPart, item.Id?.Trim() ?? string.Empty);
                events.Add(previousById.TryGetValue(key, out var previous) && SameContent(previous, item)
                    ? item with { Source = previous.Source, Confidence = previous.Confidence }
                    : item with { Source = ManualSource, Confidence = 1 });
            }
            staves.Add(staff with { Events = events.ToArray() });
        }
        return this with { Staves = staves.ToArray() };
    }

    // 比较两个事件的可编辑内容；来源、置信度、bbox 和 id 由调用方按 id 匹配，不参与内容比较。
    private static bool SameContent(ClefEvent left, ClefEvent right) =>
        left.X.Equals(right.X) &&
        string.Equals(Token(left.Kind), Token(right.Kind), StringComparison.Ordinal) &&
        string.Equals(Token(left.Size) ?? DefaultSize, Token(right.Size) ?? DefaultSize, StringComparison.Ordinal) &&
        left.Courtesy == right.Courtesy && left.Active == right.Active && left.Measure == right.Measure;

    // 以谱表和事件 id 建立索引，便于对比修改前后的同一事件。
    private static Dictionary<(int System, int Staff, int StaffInPart, string Id), ClefEvent> EventIndex(ClefTimeline? timeline)
    {
        var index = new Dictionary<(int System, int Staff, int StaffInPart, string Id), ClefEvent>();
        if (timeline?.Staves is null) return index;
        foreach (var staff in timeline.Staves)
        {
            if (staff?.Events is null) continue;
            foreach (var item in staff.Events)
            {
                if (item is null) continue;
                index.TryAdd((staff.System, staff.Staff, staff.StaffInPart, item.Id?.Trim() ?? string.Empty), item);
            }
        }
        return index;
    }

    private double EffectiveInterline(double? fallbackInterline)
    {
        var interline = Interline > 0 && double.IsFinite(Interline) ? Interline : fallbackInterline ?? 0;
        if (interline <= 0 || !double.IsFinite(interline)) throw new ArgumentException("Clef timeline requires a positive interline.");
        return interline;
    }

    private static string? Token(string? value) => string.IsNullOrWhiteSpace(value) ? null : value.Trim().ToLowerInvariant();
}

// 一次人工谱号修改的前后时间轴记录：保存在修订快照的 ClefChange 中，旧修订本身永不修改。
// Operator 是提交修改的操作者（默认 local-user），RecordedAt 统一用 UTC 记录保存时刻。
public sealed record ClefChange(ClefTimeline? Before, ClefTimeline After, string Operator, DateTimeOffset RecordedAt);
