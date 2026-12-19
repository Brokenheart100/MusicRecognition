using System.Security.Cryptography;
using System.Text;
using MusicRecognition.Application;
using MusicRecognition.Application.Commands;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using MusicRecognition.Application.Serialization;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;
using Xunit;

public sealed class ClefRevisionTests
{
    private const string Token = "0123456789abcdef0123456789abcdef";

    [Fact]
    public async Task Timeline_revision_recomputes_preserves_note_metadata_and_records_immutable_change()
    {
        var job = Job("Ready", 1);
        var beforeTimeline = Timeline(
            E("e1", 10, kind: "treble", source: "engine", confidence: 0.9),
            E("e2", 50, kind: "bass", source: "visual", confidence: 0.6));
        var oldReview = new ClefReview(1, "needs_review",
            [new ClefIssue("missing_start_clef", 1, 1, 1, 10, "unknown", "timeline", 2)],
            [new ClefCandidate(1, 1, 1, "bass", 0.4, 10, 20, 30, 40, false, 0.4, 1)],
            new ClefResolution(2, 1, 1), 3);
        var r1Id = Guid.NewGuid(); var r2Id = Guid.NewGuid(); var m1Id = Guid.NewGuid(); var m2Id = Guid.NewGuid();
        var oldPlacement1 = new AnnotationPlacement(false, 100, 120);
        var oldStyle1 = new AnnotationStyle(11, "#111111");
        var oldPlacement2 = new AnnotationPlacement(true, null, null);
        var oldStyle2 = new AnnotationStyle(12, "#222222");
        var oldR1 = NoteWith(r1Id, 5, 1, new Pitch(Step.C, 0, 4), oldPlacement1, oldStyle1, region: true, chordId: 3);
        var oldR2 = NoteWith(r2Id, 6, 2, new Pitch(Step.D, 0, 4), oldPlacement2, oldStyle2, region: true, chordId: 4);
        var oldM1 = NoteWith(m1Id, -1, 1, new Pitch(Step.E, 0, 4), manual: true);
        var oldM2 = NoteWith(m2Id, -2, 1, new Pitch(Step.F, 0, 4), manual: true);
        var oldSnapshot = new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC,
            [oldR1, oldR2, oldM1, oldM2], ["old warning"], AnnotationStyle.Default, beforeTimeline, oldReview);
        var repo = new Repository(); repo.Jobs.Add(job);
        repo.Revisions.Add(new ScoreRevision { JobId = job.Id, Version = 1, State = "Ready", Snapshot = ScoreJson.Write(oldSnapshot) });
        var immutableOldSnapshot = repo.Revisions[0].Snapshot;
        var returningId = Guid.NewGuid();
        var engineNotes = new[]
        {
            NoteWith(Guid.NewGuid(), 5, 1, new Pitch(Step.E, 0, 4), chordId: 3),
            NoteWith(Guid.NewGuid(), 6, 2, new Pitch(Step.D, 0, 4), chordId: 4),
            NoteWith(returningId, 9, 3, new Pitch(Step.F, 0, 4)),
        };
        var newReview = new ClefReview(1, "pass", [], [], new ClefResolution(3, 2, 0), 0);
        var fake = new FakeEngine
        {
            Factory = timeline => new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC,
                engineNotes, ["new warning"], AnnotationStyle.Default, timeline, newReview),
        };
        var service = new ScoreService(repo, new ThrowStorage(), fake);
        var numbering = new NumberingOptions(NumberingMode.MovableDo,
            [new KeyChange(1, new Pitch(Step.G, 0, 4), ScaleKind.Major)]);
        var editedRaw = new ClefTimeline(1, 1, 10,
        [
            new ClefStaffTimeline(1, 2, 1,
            [
                E("e1", 10, kind: "treble", size: "small", source: "engine", confidence: 0.9),
                E("e2", 50, kind: "bass", source: "visual", confidence: 0.6),
                E("e3", 120, kind: "alto", source: "engine", confidence: 0.5),
            ], 100),
        ]);
        var addedId = Guid.NewGuid();
        var request = new RevisionRequest(1,
            Corrections: [new Correction(r1Id, new Pitch(Step.D, 0, 4))],
            Numbering: numbering,
            Placements: [new PlacementChange(r1Id, new AnnotationPlacement(false, 300, 400))],
            StyleChanges: [new StyleChange(r1Id, new AnnotationStyle(10, "#abcdef"))],
            AddedNotes: [new NoteAddition(addedId, 2, 1, 1, 1, 1, new Pitch(Step.G, 0, 4), new Rect(50, 50, 8, 8))],
            RemovedNoteIds: [m2Id],
            ClefTimeline: editedRaw,
            Operator: "  alice  ");

        var view = await service.CorrectAsync(job.Id, Token, request, CancellationToken.None);

        Assert.Equal(2, view.Version);
        Assert.Equal("Queued", view.State);
        Assert.Equal(2, repo.Revisions.Count);
        Assert.Equal(immutableOldSnapshot, repo.Revisions[0].Snapshot);
        Assert.Equal(1, repo.Revisions[0].Version);
        Assert.Equal("Ready", repo.Revisions[0].State);
        Assert.Equal(1, fake.RecomputeCalls);
        Assert.Equal(job.Id, fake.Id);
        Assert.Equal(2, fake.Version);
        Assert.Equal(".pdf", fake.Extension);
        var received = fake.ReceivedTimeline!;
        var receivedEvents = received.Staves[0].Events;
        Assert.Equal("small", receivedEvents.Single(e => e.Id == "e1").Size);
        Assert.Equal("manual", receivedEvents.Single(e => e.Id == "e1").Source);
        Assert.Equal(1, receivedEvents.Single(e => e.Id == "e1").Confidence);
        Assert.Equal("visual", receivedEvents.Single(e => e.Id == "e2").Source);
        Assert.Equal(0.6, receivedEvents.Single(e => e.Id == "e2").Confidence);
        Assert.Equal("manual", receivedEvents.Single(e => e.Id == "e3").Source);

        var notes = view.Score.Notes;
        Assert.Equal(5, notes.Length);
        var r1 = Assert.Single(notes, n => n.Id == r1Id);
        Assert.Equal(5, r1.InterId);
        Assert.Equal(new Pitch(Step.D, 0, 4), r1.Pitch);
        Assert.Equal(new AnnotationPlacement(false, 300, 400), r1.Placement);
        Assert.Equal(new AnnotationStyle(10, "#abcdef"), r1.Style);
        Assert.True(r1.RegionRecognized);
        Assert.Equal(Numbering.Convert(new Pitch(Step.D, 0, 4), 1, numbering), r1.Label);
        var r2 = Assert.Single(notes, n => n.Id == r2Id);
        Assert.Equal(oldPlacement2, r2.Placement);
        Assert.Equal(oldStyle2, r2.Style);
        Assert.True(r2.RegionRecognized);
        Assert.Equal(Numbering.Convert(new Pitch(Step.D, 0, 4), 2, numbering), r2.Label);
        var returning = Assert.Single(notes, n => n.InterId == 9);
        Assert.Equal(returningId, returning.Id);
        var m1 = Assert.Single(notes, n => n.Id == m1Id);
        Assert.True(m1.Manual);
        Assert.DoesNotContain(notes, n => n.Id == m2Id);
        var added = Assert.Single(notes, n => n.Id == addedId);
        Assert.True(added.Manual);
        Assert.True(added.InterId < 0);
        Assert.Equal(Numbering.Convert(added.Pitch, added.Measure, numbering), added.Label);

        Assert.Same(received, view.Score.ClefTimeline);
        Assert.Same(newReview, view.Score.ClefReview);
        Assert.Equal(numbering, view.Score.Numbering);
        Assert.Equal(["new warning"], view.Score.Warnings);
        var change = view.Score.ClefChange;
        Assert.NotNull(change);
        Assert.NotNull(change!.Before);
        Assert.True(change.Before!.ContentEquals(beforeTimeline));
        Assert.Same(received, change.After);
        Assert.Equal("alice", change.Operator);
        Assert.Equal(TimeSpan.Zero, change.RecordedAt.Offset);
        Assert.True(change.RecordedAt > DateTimeOffset.UtcNow.AddMinutes(-5));
        var stored = ScoreJson.Read<ScoreSnapshot>(repo.Revisions[1].Snapshot);
        Assert.NotNull(stored.ClefChange);
        Assert.Equal("alice", stored.ClefChange!.Operator);
        Assert.Equal(5, stored.Notes.Length);
        Assert.Equal("e3", stored.ClefTimeline!.Staves[0].Events[2].Id);
    }

    [Fact]
    public async Task Invalid_clef_timeline_is_rejected_before_recompute_or_new_revision()
    {
        var job = Job("Ready", 1);
        var oldSnapshot = new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC,
            [NoteWith(Guid.NewGuid(), 5, 1, new Pitch(Step.C, 0, 4))], [], ClefTimeline: Timeline(E("e1", 10)));
        var repo = new Repository(); repo.Jobs.Add(job);
        repo.Revisions.Add(new ScoreRevision { JobId = job.Id, Version = 1, State = "Ready", Snapshot = ScoreJson.Write(oldSnapshot) });
        var fake = new FakeEngine { Factory = _ => throw new InvalidOperationException("Recompute must not run.") };
        var service = new ScoreService(repo, new ThrowStorage(), fake);
        var invalid = new ClefTimeline(1, 1, 10, [new ClefStaffTimeline(1, 1, 1, [E("bad", 10, kind: "soprano")])]);

        var error = await Assert.ThrowsAsync<ArgumentException>(() => service.CorrectAsync(job.Id, Token,
            new RevisionRequest(1, [], NumberingOptions.FixedC, ClefTimeline: invalid), CancellationToken.None));

        Assert.Contains("Unsupported clef kind", error.Message);
        Assert.Equal(0, fake.RecomputeCalls);
        Assert.Single(repo.Revisions);
    }

    [Fact]
    public async Task Revision_without_clef_timeline_keeps_existing_behavior_and_does_not_call_engine()
    {
        var job = Job("Ready", 1);
        var timeline = Timeline(E("e1", 10));
        var noteId = Guid.NewGuid();
        var oldSnapshot = new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC,
            [NoteWith(noteId, 5, 1, new Pitch(Step.C, 0, 4))], [], ClefTimeline: timeline);
        var repo = new Repository(); repo.Jobs.Add(job);
        repo.Revisions.Add(new ScoreRevision { JobId = job.Id, Version = 1, State = "Ready", Snapshot = ScoreJson.Write(oldSnapshot) });
        var fake = new FakeEngine { Factory = _ => throw new InvalidOperationException("Recompute must not run.") };
        var service = new ScoreService(repo, new ThrowStorage(), fake);

        var view = await service.CorrectAsync(job.Id, Token,
            new RevisionRequest(1, [], NumberingOptions.FixedC), CancellationToken.None);

        Assert.Equal(2, view.Version);
        Assert.Equal(0, fake.RecomputeCalls);
        Assert.Null(view.Score.ClefChange);
        Assert.NotNull(view.Score.ClefTimeline);
        Assert.Equal("e1", view.Score.ClefTimeline!.Staves[0].Events[0].Id);
        Assert.Equal(noteId, Assert.Single(view.Score.Notes).Id);
    }

    [Fact]
    public async Task Timeline_revision_defaults_operator_and_marks_all_events_manual_when_old_timeline_is_missing()
    {
        var job = Job("Ready", 1);
        var oldSnapshot = new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC,
            [NoteWith(Guid.NewGuid(), 5, 1, new Pitch(Step.C, 0, 4))], []);
        var repo = new Repository(); repo.Jobs.Add(job);
        repo.Revisions.Add(new ScoreRevision { JobId = job.Id, Version = 1, State = "Ready", Snapshot = ScoreJson.Write(oldSnapshot) });
        var fake = new FakeEngine
        {
            Factory = timeline => new ScoreSnapshot(1000, 1000, 10, "Audiveris", NumberingOptions.FixedC,
                [NoteWith(Guid.NewGuid(), 5, 1, new Pitch(Step.E, 0, 4))], [], AnnotationStyle.Default, timeline),
        };
        var service = new ScoreService(repo, new ThrowStorage(), fake);
        var submitted = Timeline(E("e1", 10, source: "engine", confidence: 0.8));

        var view = await service.CorrectAsync(job.Id, Token,
            new RevisionRequest(1, [], NumberingOptions.FixedC, ClefTimeline: submitted), CancellationToken.None);

        var change = view.Score.ClefChange;
        Assert.NotNull(change);
        Assert.Null(change!.Before);
        Assert.Same(fake.ReceivedTimeline, change.After);
        Assert.Equal("local-user", change.Operator);
        Assert.Equal("manual", Assert.Single(fake.ReceivedTimeline!.Staves[0].Events).Source);
        Assert.Equal(1, fake.ReceivedTimeline!.Staves[0].Events[0].Confidence);
        Assert.Equal(new Pitch(Step.E, 0, 4), Assert.Single(view.Score.Notes).Pitch);
    }

    [Fact]
    public async Task Musicxml_artifact_reuses_latest_generated_file_after_plain_revision()
    {
        var job = Job("Ready", 3, ".pdf");
        var storage = new TempStorage();
        try
        {
            var repo = new Repository(); repo.Jobs.Add(job);
            var service = new ScoreService(repo, storage);
            var rawDirectory = Path.Combine(storage.Directory, "raw");
            Directory.CreateDirectory(rawDirectory);
            await File.WriteAllTextAsync(Path.Combine(rawDirectory, "score.mxl"), "raw");
            var patchedPath = Path.Combine(storage.Directory, "score-2.mxl");
            await File.WriteAllTextAsync(patchedPath, "patched");

            var file = await service.ArtifactAsync(job.Id, null, "score.mxl", Token, CancellationToken.None);

            Assert.Equal(patchedPath, file.Path);
        }
        finally
        {
            if (Directory.Exists(storage.Directory)) Directory.Delete(storage.Directory, true);
        }
    }

    [Fact]
    public async Task Musicxml_artifact_prefers_current_revision_file_and_falls_back_to_raw()
    {
        var job = Job("Ready", 2, ".pdf");
        var storage = new TempStorage();
        try
        {
            var repo = new Repository(); repo.Jobs.Add(job);
            var service = new ScoreService(repo, storage);
            var rawDirectory = Path.Combine(storage.Directory, "raw");
            Directory.CreateDirectory(rawDirectory);
            var rawPath = Path.Combine(rawDirectory, "score.mxl");
            await File.WriteAllTextAsync(rawPath, "raw");
            var fallback = await service.ArtifactAsync(job.Id, null, "score.mxl", Token, CancellationToken.None);
            Assert.Equal(rawPath, fallback.Path);
            var patchedPath = Path.Combine(storage.Directory, "score-2.mxl");
            await File.WriteAllTextAsync(patchedPath, "patched");
            var patched = await service.ArtifactAsync(job.Id, null, "score.mxl", Token, CancellationToken.None);
            Assert.Equal(patchedPath, patched.Path);
            Assert.Equal("application/vnd.recordare.musicxml", patched.ContentType);
            Assert.Equal($"score-{job.Id}.mxl", patched.DownloadName);
        }
        finally
        {
            if (Directory.Exists(storage.Directory)) Directory.Delete(storage.Directory, true);
        }
    }

    private static ClefEvent E(string id, double x, string kind = "treble", string size = "normal", bool courtesy = false,
        bool active = true, string source = "engine", double confidence = 0.9, int? measure = null) =>
        new(id, x, kind, size, courtesy, active, source, confidence, [x, 0, 10, 20], measure);

    private static ClefTimeline Timeline(params ClefEvent[] events) =>
        new(1, 1, 10, [new ClefStaffTimeline(1, 2, 1, events, 100)]);

    private static Note NoteWith(Guid id, int interId, int measure, Pitch pitch, AnnotationPlacement? placement = null,
        AnnotationStyle? style = null, bool manual = false, bool region = false, int? chordId = null) =>
        new(id, interId, measure, 1, 1, 1, pitch, new Rect(10 + measure, 10, 8, 8),
            Numbering.Convert(pitch, measure, NumberingOptions.FixedC), placement, style, 1, manual, region, chordId, 1);

    private static ScoreJob Job(string state, int revision, string extension = ".pdf") => new()
    {
        Id = Guid.NewGuid(),
        TokenHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Token))),
        State = state,
        CurrentRevision = revision,
        Extension = extension,
    };

    private sealed class FakeEngine : IRecognitionEngine
    {
        public int RecomputeCalls { get; private set; }
        public Guid Id { get; private set; }
        public int Version { get; private set; }
        public string Extension { get; private set; } = "";
        public ClefTimeline? ReceivedTimeline { get; private set; }
        public Func<ClefTimeline, ScoreSnapshot>? Factory { get; set; }

        public Task<ScoreSnapshot> RecomputeClefAsync(Guid id, int version, string extension, ClefTimeline timeline, CancellationToken ct)
        {
            RecomputeCalls++; Id = id; Version = version; Extension = extension; ReceivedTimeline = timeline;
            return Task.FromResult((Factory ?? throw new InvalidOperationException("Factory missing."))(timeline));
        }

        public Task<ScoreSnapshot> RecognizeAsync(Guid id, string extension, CancellationToken ct, PreprocessingMode preprocessing = PreprocessingMode.None, RecognitionEngineKind engine = RecognitionEngineKind.Audiveris, MusicFontFamily musicFamily = MusicFontFamily.Auto, string? rawDirectory = null) => throw new NotSupportedException();
        public Task RenderAsync(Guid id, int version, string extension, ScoreSnapshot snapshot, CancellationToken ct) => throw new NotSupportedException();
        public Task<PreparedDocument> PrepareDocumentAsync(Guid id, string extension, CancellationToken ct) => throw new NotSupportedException();
        public Task MergeDocumentAsync(Guid id, int version, DocumentExportSnapshot snapshot, CancellationToken ct) => throw new NotSupportedException();
    }

    private sealed class Repository : IScoreRepository
    {
        public List<ScoreJob> Jobs { get; } = [];
        public List<ScoreRevision> Revisions { get; } = [];
        public Task<ScoreJob?> FindJobAsync(Guid id, CancellationToken ct) => Task.FromResult(Jobs.SingleOrDefault(j => j.Id == id));
        public Task<ScoreJob?> FindRequestAsync(string hash, CancellationToken ct) => Task.FromResult<ScoreJob?>(null);
        public Task<ScoreRevision?> FindRevisionAsync(Guid id, int version, CancellationToken ct) => Task.FromResult(Revisions.SingleOrDefault(r => r.JobId == id && r.Version == version));
        public Task<ScoreJob[]> FindPagesAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Jobs.Where(j => j.ParentId == parentId).ToArray());
        public Task<PageJobView[]> PageViewsAsync(Guid parentId, CancellationToken ct) => Task.FromResult(Array.Empty<PageJobView>());
        public void Add(ScoreJob job) => Jobs.Add(job);
        public void Add(ScoreRevision revision) => Revisions.Add(revision);
        public Task SaveAsync(CancellationToken ct) => Task.CompletedTask;
        public void Clear() { }
    }

    private sealed class ThrowStorage : IScoreStorage
    {
        public string JobDirectory(Guid id) => throw new NotSupportedException();
        public Task<(string Extension, string Hash)> SaveSourceAsync(Guid id, Stream stream, string filename, CancellationToken ct) => throw new NotSupportedException();
        public void DiscardSource(Guid id, string extension) { }
    }

    private sealed class TempStorage : IScoreStorage
    {
        public string Directory { get; } = Path.Combine(Path.GetTempPath(), "musicrecognition-clef-" + Guid.NewGuid().ToString("N"));
        public string JobDirectory(Guid id) => Directory;
        public Task<(string Extension, string Hash)> SaveSourceAsync(Guid id, Stream stream, string filename, CancellationToken ct) => throw new NotSupportedException();
        public void DiscardSource(Guid id, string extension) { }
    }
}
