using MusicRecognition.Application.Commands;
using MusicRecognition.Application.Mappings;
using MusicRecognition.Application.Validators;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;
using Xunit;

public sealed class RevisionHelperTests
{
    [Fact]
    public void Validator_checks_shape_and_returns_normalized_revision_data()
    {
        var raw = RawNote(5, new Pitch(Step.C, 0, 4));
        var manual = ManualNote(-1, new Pitch(Step.E, 0, 4));
        var snapshot = Snapshot(raw, manual);
        var addedId = Guid.NewGuid();
        var request = new RevisionRequest(1,
            Corrections: [new Correction(raw.Id, new Pitch(Step.D, 0, 4))],
            Numbering: NumberingOptions.FixedC,
            Placements: [new PlacementChange(raw.Id, new AnnotationPlacement(false, 20, 30))],
            StyleChanges: [new StyleChange(raw.Id, new AnnotationStyle(10, "#abcdef"))],
            AddedNotes: [new NoteAddition(addedId, 1, 1, 1, 1, 1, new Pitch(Step.E, 0, 4), new Rect(20, 20, 8, 8))],
            RemovedNoteIds: [manual.Id]);

        RevisionRequestValidator.ValidateShape(request);
        var validated = RevisionRequestValidator.Validate(request, snapshot);

        Assert.Equal(new Pitch(Step.D, 0, 4), validated.Corrections[raw.Id]);
        Assert.Equal(new AnnotationPlacement(false, 20, 30), validated.Placements[raw.Id]);
        Assert.Equal(new AnnotationStyle(10, "#abcdef"), validated.StyleChanges[raw.Id]);
        Assert.Equal(addedId, Assert.Single(validated.Additions).Id);
        Assert.Single(validated.Removals);
        Assert.Contains(manual.Id, validated.Removals);
    }

    [Fact]
    public void Validator_preserves_validation_messages_and_types()
    {
        var raw = RawNote(5, new Pitch(Step.C, 0, 4));
        var snapshot = Snapshot(raw);

        var missing = Assert.Throws<ArgumentException>(() => RevisionRequestValidator.ValidateShape(new RevisionRequest(1, [], null!)));
        Assert.Equal("Missing or excessive corrections.", missing.Message);
        var tooMany = Assert.Throws<ArgumentException>(() => RevisionRequestValidator.ValidateShape(new RevisionRequest(1, new Correction[10001], NumberingOptions.FixedC)));
        Assert.Equal("Missing or excessive corrections.", tooMany.Message);

        var unknown = Assert.Throws<ArgumentException>(() => RevisionRequestValidator.Validate(
            new RevisionRequest(1, [new Correction(Guid.NewGuid(), new Pitch(Step.D, 0, 4))], NumberingOptions.FixedC), snapshot));
        Assert.Equal("Corrections contain duplicate or unknown note IDs.", unknown.Message);

        var notManual = Assert.Throws<ArgumentException>(() => RevisionRequestValidator.Validate(
            new RevisionRequest(1, [], NumberingOptions.FixedC, RemovedNoteIds: [raw.Id]), snapshot));
        Assert.Equal("Only manually added notes can be removed.", notManual.Message);

        var outside = new NoteAddition(Guid.NewGuid(), 1, 1, 1, 1, 1, new Pitch(Step.C, 0, 4), new Rect(995, 20, 8, 8));
        var bounds = Assert.Throws<ArgumentException>(() => RevisionRequestValidator.Validate(
            new RevisionRequest(1, [], NumberingOptions.FixedC, AddedNotes: [outside]), snapshot));
        Assert.Equal("Added note bounds must be a positive rectangle inside the page.", bounds.Message);
    }

    [Fact]
    public void Merger_inherits_recomputed_note_metadata_and_applies_manual_note_revisions()
    {
        var raw5Id = Guid.NewGuid();
        var raw6Id = Guid.NewGuid();
        var raw5 = RawNote(raw5Id, 5, new Pitch(Step.C, 0, 4), new AnnotationPlacement(false, 100, 120), new AnnotationStyle(11, "#111111"), region: true);
        var raw6 = RawNote(raw6Id, 6, new Pitch(Step.D, 0, 4), new AnnotationPlacement(true, null, null), new AnnotationStyle(12, "#222222"));
        var keptManual = ManualNote(-1, new Pitch(Step.E, 0, 4));
        var removedManual = ManualNote(-2, new Pitch(Step.F, 0, 4));
        var snapshot = Snapshot(raw5, raw6, keptManual, removedManual);
        var recomputed = Snapshot(
            RawNote(Guid.NewGuid(), 5, new Pitch(Step.E, 0, 4)),
            RawNote(Guid.NewGuid(), 6, new Pitch(Step.D, 0, 4)),
            RawNote(Guid.NewGuid(), 7, new Pitch(Step.G, 0, 4)));
        var addedId = Guid.NewGuid();
        var request = new RevisionRequest(1,
            Corrections: [new Correction(raw5Id, new Pitch(Step.D, 0, 4))],
            Numbering: NumberingOptions.FixedC,
            Placements: [new PlacementChange(raw5Id, new AnnotationPlacement(false, 300, 400))],
            StyleChanges: [new StyleChange(raw5Id, new AnnotationStyle(10, "#abcdef"))],
            AddedNotes: [new NoteAddition(addedId, 2, 1, 1, 1, 1, new Pitch(Step.G, 0, 4), new Rect(50, 50, 8, 8))],
            RemovedNoteIds: [removedManual.Id]);
        var validated = RevisionRequestValidator.Validate(request, snapshot);
        var numbering = NumberingOptions.FixedC;

        var notes = ClefRevisionMerger.MergeNotes(snapshot, recomputed, validated, numbering);

        Assert.Equal(5, notes.Length);
        var merged5 = Assert.Single(notes, n => n.InterId == 5);
        Assert.Equal(raw5Id, merged5.Id);
        Assert.Equal(new Pitch(Step.D, 0, 4), merged5.Pitch);
        Assert.Equal(new AnnotationPlacement(false, 300, 400), merged5.Placement);
        Assert.Equal(new AnnotationStyle(10, "#abcdef"), merged5.Style);
        Assert.True(merged5.RegionRecognized);
        Assert.Equal(Numbering.Convert(new Pitch(Step.D, 0, 4), 1, numbering), merged5.Label);
        var merged6 = Assert.Single(notes, n => n.InterId == 6);
        Assert.Equal(raw6Id, merged6.Id);
        Assert.Equal(new AnnotationPlacement(true, null, null), merged6.Placement);
        Assert.Equal(new AnnotationStyle(12, "#222222"), merged6.Style);
        Assert.Single(notes, n => n.InterId == 7);
        var manual = Assert.Single(notes, n => n.Id == keptManual.Id);
        Assert.True(manual.Manual);
        Assert.Equal(-1, manual.InterId);
        Assert.DoesNotContain(notes, n => n.Id == removedManual.Id);
        var added = Assert.Single(notes, n => n.Id == addedId);
        Assert.True(added.Manual);
        Assert.Equal(-3, added.InterId);
        Assert.Equal(Numbering.Convert(new Pitch(Step.G, 0, 4), 2, numbering), added.Label);
    }

    [Fact]
    public void Merger_composes_recomputed_snapshot_with_clef_change_and_keeps_plain_path()
    {
        var oldTimeline = Timeline("e1", 10, "treble");
        var editedTimeline = Timeline("e2", 20, "bass");
        var snapshot = Snapshot([], oldTimeline);
        var notes = Array.Empty<Note>();
        var numbering = NumberingOptions.FixedC;

        var plain = ClefRevisionMerger.ComposeSnapshot(snapshot, null, null, notes, numbering, AnnotationStyle.Default, null);
        Assert.Null(plain.ClefChange);
        Assert.Same(oldTimeline, plain.ClefTimeline);
        Assert.Same(numbering, plain.Numbering);
        Assert.Equal(AnnotationStyle.Default, plain.AnnotationStyle);

        var recomputed = snapshot with { Warnings = ["new warning"], ClefTimeline = null, ClefReview = new ClefReview(1, "pass", [], [], new ClefResolution(1, 0, 0), 0) };
        var updated = ClefRevisionMerger.ComposeSnapshot(snapshot, recomputed, editedTimeline, notes, numbering, new AnnotationStyle(9, "#123456"), "  alice  ");
        Assert.Equal(new[] { "new warning" }, updated.Warnings);
        Assert.Same(editedTimeline, updated.ClefTimeline);
        var change = Assert.IsType<ClefChange>(updated.ClefChange);
        Assert.Same(oldTimeline, change.Before);
        Assert.Same(editedTimeline, change.After);
        Assert.Equal("alice", change.Operator);
        Assert.Equal(TimeSpan.Zero, change.RecordedAt.Offset);
    }

    private static Note RawNote(int interId, Pitch pitch) => new(Guid.NewGuid(), interId, 1, 1, 1, 1, pitch, new Rect(10, 10, 8, 8),
        Numbering.Convert(pitch, 1, NumberingOptions.FixedC), System: 1);

    private static Note RawNote(Guid id, int interId, Pitch pitch, AnnotationPlacement? placement = null, AnnotationStyle? style = null, bool region = false) =>
        new(id, interId, 1, 1, 1, 1, pitch, new Rect(10 + interId, 10, 8, 8),
            Numbering.Convert(pitch, 1, NumberingOptions.FixedC), placement, style, 1, RegionRecognized: region, StaffInPart: 1);

    private static Note ManualNote(int interId, Pitch pitch) => new(Guid.NewGuid(), interId, 1, 1, 1, 1, pitch, new Rect(10, 10, 8, 8),
        Numbering.Convert(pitch, 1, NumberingOptions.FixedC), System: 1, Manual: true);

    private static ScoreSnapshot Snapshot(params Note[] notes) => new(1000, 1000, 10, "Audiveris",
        NumberingOptions.FixedC, notes, [], AnnotationStyle.Default);

    private static ScoreSnapshot Snapshot(Note[] notes, ClefTimeline timeline) => new(1000, 1000, 10, "Audiveris",
        NumberingOptions.FixedC, notes, [], AnnotationStyle.Default, timeline);

    private static ClefTimeline Timeline(string id, double x, string kind) =>
        new(1, 1, 10, [new ClefStaffTimeline(1, 1, 1, [new ClefEvent(id, x, kind, "normal", false, true, "engine", 0.9, [x, 0, 10, 20], 1)], 100)]);
}
