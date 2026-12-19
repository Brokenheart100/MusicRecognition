using MusicRecognition.Domain.ValueObjects;
using Xunit;

public sealed class ClefTimelineTests
{
    private static ClefEvent E(string id, double x, string kind = "treble", string size = "normal", bool courtesy = false,
        bool active = true, string source = "engine", double confidence = 0.9, int? measure = null) =>
        new(id, x, kind, size, courtesy, active, source, confidence, [x, 0, 10, 20], measure);

    private static ClefTimeline Timeline(params ClefEvent[] events) =>
        new(1, 1, 10, [new ClefStaffTimeline(1, 2, 1, events, 100)]);

    [Fact]
    public void Normalize_sorts_events_canonicalizes_values_and_forces_courtesy_inactive()
    {
        var raw = new ClefTimeline(0, 0, 0,
        [
            new ClefStaffTimeline(1, 2, 1,
            [
                E("b", 50, kind: "Treble", size: "Small", courtesy: true, active: true, source: "ENGINE", confidence: 0.5),
                E("a", 10, kind: "BASS", size: "NORMAL"),
            ]),
        ]);

        var normalized = raw.Normalize(1000, 1000, 10);

        Assert.Equal(1, normalized.SchemaVersion);
        Assert.Equal(1, normalized.RuleVersion);
        Assert.Equal(10, normalized.Interline);
        var staff = Assert.Single(normalized.Staves);
        Assert.Equal("a,b", string.Join(",", staff.Events.Select(e => e.Id)));
        var courtesy = staff.Events[1];
        Assert.True(courtesy.Courtesy);
        Assert.False(courtesy.Active);
        Assert.Equal("treble", courtesy.Kind);
        Assert.Equal("small", courtesy.Size);
        Assert.Equal("engine", courtesy.Source);
        Assert.Equal("bass", staff.Events[0].Kind);
    }

    [Fact]
    public void Validate_rejects_unsupported_kind_size_courtesy_state_and_page_bounds()
    {
        Assert.Throws<ArgumentException>(() => Timeline(E("a", 10, kind: "soprano")).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", 10, size: "large")).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", 10, courtesy: true, active: true)).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", 1000)).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", -1)).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", double.NaN)).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", 50), E("b", 10)).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("a", 10), E("b", 10, kind: "bass")).Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("same", 10), E("same", 50, kind: "bass")).Validate(1000, 1000, 10));
        var duplicateStaff = new ClefTimeline(1, 1, 10,
        [
            new ClefStaffTimeline(1, 2, 1, [E("a", 10)]),
            new ClefStaffTimeline(1, 2, 1, [E("b", 50)]),
        ]);
        Assert.Throws<ArgumentException>(() => duplicateStaff.Validate(1000, 1000, 10));
        Assert.Throws<ArgumentException>(() => Timeline(E("", 10)).Validate(1000, 1000, 10));
    }

    [Fact]
    public void Zero_staff_in_part_is_allowed_for_single_staff_parts()
    {
        var timeline = new ClefTimeline(1, 1, 10, [new ClefStaffTimeline(1, 2, 0, [E("a", 10)])]);
        timeline.Validate(1000, 1000, 10);
        Assert.Equal(0, Assert.Single(timeline.Normalize(1000, 1000, 10).Staves).StaffInPart);
    }

    [Fact]
    public void Validate_rejects_conflicting_active_events_within_eight_tenths_of_interline()
    {
        var conflict = Timeline(E("a", 10, kind: "treble"), E("b", 18, kind: "bass"));
        var error = Assert.Throws<ArgumentException>(() => conflict.Validate(1000, 1000, 10));
        Assert.Contains("Conflicting", error.Message);
        // 同种类近邻、距离超过 0.8 行距或非活跃事件都不构成冲突。
        Timeline(E("a", 10, kind: "treble"), E("b", 18, kind: "treble")).Validate(1000, 1000, 10);
        Timeline(E("a", 10, kind: "treble"), E("b", 19, kind: "bass")).Validate(1000, 1000, 10);
        Timeline(E("a", 10, kind: "treble"), E("b", 18, kind: "bass", active: false)).Validate(1000, 1000, 10);
        Timeline(E("a", 10, kind: "treble"), E("b", 18, kind: "bass", courtesy: true, active: false)).Validate(1000, 1000, 10);
        // 缺失 interline 时使用页面快照传入的 fallback 行距。
        var fallback = new ClefTimeline(1, 1, 0, [new ClefStaffTimeline(1, 2, 1, [E("a", 10, kind: "treble"), E("b", 18, kind: "bass")])]);
        Assert.Throws<ArgumentException>(() => fallback.Validate(1000, 1000, 10));
    }

    [Fact]
    public void Mark_manual_changes_marks_edited_and_added_events_and_preserves_unchanged_evidence()
    {
        var before = Timeline(E("e1", 10, source: "engine", confidence: 0.8), E("e2", 50, kind: "bass", source: "visual", confidence: 0.6));
        var rawAfter = Timeline(
            E("e1", 10, source: "manual", confidence: 0.2),
            E("e2", 50, kind: "alto", source: "visual", confidence: 0.6),
            E("e3", 80, kind: "tenor", source: "engine", confidence: 0.4));

        var normalized = rawAfter.Normalize(1000, 1000, 10);
        Assert.False(normalized.ContentEquals(before));
        Assert.True(before.ContentEquals(before));
        Assert.Equal("e2,e3", string.Join(",", normalized.ChangedEvents(before).Select(e => e.Id)));

        var after = normalized.MarkManualChanges(before);
        var events = after.Staves[0].Events;
        Assert.Equal("engine", events[0].Source);
        Assert.Equal(0.8, events[0].Confidence);
        Assert.Equal("manual", events[1].Source);
        Assert.Equal(1, events[1].Confidence);
        Assert.Equal("manual", events[2].Source);
        Assert.Equal(1, events[2].Confidence);
        Assert.All(normalized.MarkManualChanges(null).Staves[0].Events, item =>
        {
            Assert.Equal("manual", item.Source);
            Assert.Equal(1, item.Confidence);
        });
    }

    [Fact]
    public void Timeline_comparison_detects_removed_and_moved_events()
    {
        var before = Timeline(E("e1", 10), E("e2", 50, kind: "bass"));
        var removed = Timeline(E("e1", 10));
        Assert.False(removed.ContentEquals(before));
        var moved = Timeline(E("e1", 11), E("e2", 50, kind: "bass"));
        var changed = moved.ChangedEvents(before);
        Assert.Equal("e1", Assert.Single(changed).Id);
    }
}
