using MusicRecognition.Application;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Enums;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Application.Handlers;
using MusicRecognition.Application.Interfaces;
using Xunit;

public sealed class RecognitionEngineTests
{
    private const string Token = "0123456789abcdef0123456789abcdef";

    [Fact]
    public async Task Default_remains_audiveris_and_repeat_request_is_idempotent()
    {
        var repo = new MemoryRepository(); var files = new SourceStorage();
        var service = new ScoreService(repo, files);
        var first = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "request-one", CancellationToken.None);
        Assert.Equal(RecognitionEngineKind.Audiveris, first.Engine);
        Assert.Equal(MusicFontFamily.Auto, first.MusicFamily);
        var same = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "request-one", CancellationToken.None);
        Assert.Equal(first.Id, same.Id);
        var conflict = await Assert.ThrowsAsync<RequestFailure>(() => service.ImportAsync(Stream.Null, "piano.pdf", Token, "request-one", CancellationToken.None, preprocessing: PreprocessingMode.Adaptive));
        Assert.Equal(409, conflict.Status);
        var adaptive = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "request-two", CancellationToken.None, preprocessing: PreprocessingMode.Adaptive);
        Assert.Equal(RecognitionEngineKind.Audiveris, adaptive.Engine);
        Assert.Equal(PreprocessingMode.Adaptive, repo.Jobs.Single(j => j.Id == adaptive.Id).Preprocessing);
    }

    [Fact]
    public async Task Music_font_family_is_persisted_and_part_of_idempotency()
    {
        var repo = new MemoryRepository(); var files = new SourceStorage();
        var service = new ScoreService(repo, files);
        var first = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "font-one", CancellationToken.None, musicFamily: MusicFontFamily.Leland);
        Assert.Equal(MusicFontFamily.Leland, first.MusicFamily);
        Assert.Equal(MusicFontFamily.Leland, repo.Jobs.Single(j => j.Id == first.Id).MusicFamily);
        var same = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "font-one", CancellationToken.None, musicFamily: MusicFontFamily.Leland);
        Assert.Equal(first.Id, same.Id);
        var conflict = await Assert.ThrowsAsync<RequestFailure>(() => service.ImportAsync(Stream.Null, "piano.pdf", Token, "font-one", CancellationToken.None));
        Assert.Equal("idempotency-conflict", conflict.Code);
        var bravura = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "font-two", CancellationToken.None, musicFamily: MusicFontFamily.Bravura);
        Assert.Equal(MusicFontFamily.Bravura, bravura.MusicFamily);
        var primus = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "font-four", CancellationToken.None, musicFamily: MusicFontFamily.Primus);
        Assert.Equal(MusicFontFamily.Primus, primus.MusicFamily);
    }

    [Fact]
    public async Task Undefined_music_family_is_rejected_before_source_storage()
    {
        var files = new SourceStorage();
        var service = new ScoreService(new MemoryRepository(), files);
        var error = await Assert.ThrowsAsync<RequestFailure>(() => service.ImportAsync(Stream.Null, "piano.pdf", Token, "font-three", CancellationToken.None, musicFamily: (MusicFontFamily)999));
        Assert.Equal("invalid-music-family", error.Code);
        Assert.Equal(0, files.Saves);
    }

    [Fact]
    public void Audiveris_and_copisteria_are_defined_engines()
    {
        Assert.Equal(new[] { RecognitionEngineKind.Audiveris, RecognitionEngineKind.Copisteria }, Enum.GetValues<RecognitionEngineKind>());
        Assert.Equal(0, (int)RecognitionEngineKind.Audiveris);
        Assert.Equal(1, (int)RecognitionEngineKind.Copisteria);
    }

    [Fact]
    public async Task Copisteria_engine_is_persisted_and_part_of_idempotency()
    {
        var repo = new MemoryRepository(); var files = new SourceStorage();
        var service = new ScoreService(repo, files);
        var first = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "engine-one", CancellationToken.None, engine: RecognitionEngineKind.Copisteria);
        Assert.Equal(RecognitionEngineKind.Copisteria, first.Engine);
        Assert.Equal(RecognitionEngineKind.Copisteria, repo.Jobs.Single(j => j.Id == first.Id).Engine);
        var same = await service.ImportAsync(Stream.Null, "piano.pdf", Token, "engine-one", CancellationToken.None, engine: RecognitionEngineKind.Copisteria);
        Assert.Equal(first.Id, same.Id);
        var conflict = await Assert.ThrowsAsync<RequestFailure>(() => service.ImportAsync(Stream.Null, "piano.pdf", Token, "engine-one", CancellationToken.None, engine: RecognitionEngineKind.Audiveris));
        Assert.Equal(409, conflict.Status);
        Assert.Equal("idempotency-conflict", conflict.Code);
    }

    [Fact]
    public async Task Undefined_engine_is_rejected_before_source_storage()
    {
        var files = new SourceStorage();
        var service = new ScoreService(new MemoryRepository(), files);
        var error = await Assert.ThrowsAsync<RequestFailure>(() => service.ImportAsync(Stream.Null, "piano.pdf", Token, "request-one", CancellationToken.None, engine: (RecognitionEngineKind)999));
        Assert.Equal("invalid-engine", error.Code);
        Assert.Equal(0, files.Saves);
    }

    private sealed class SourceStorage : IScoreStorage
    {
        public int Saves;
        public string JobDirectory(Guid id) => throw new NotSupportedException();
        public void DiscardSource(Guid id, string extension) { }
        public Task<(string Extension,string Hash)> SaveSourceAsync(Guid id,Stream content,string name,CancellationToken ct)
        { Saves++; return Task.FromResult((".pdf","same-file-hash")); }
    }
    private sealed class MemoryRepository : IScoreRepository
    {
        public List<ScoreJob> Jobs { get; } = [];
        public Task<ScoreJob?> FindJobAsync(Guid id,CancellationToken ct) => Task.FromResult(Jobs.SingleOrDefault(j=>j.Id==id));
        public Task<ScoreJob?> FindRequestAsync(string hash,CancellationToken ct) => Task.FromResult(Jobs.SingleOrDefault(j=>j.RequestHash==hash));
        public Task<ScoreRevision?> FindRevisionAsync(Guid id,int version,CancellationToken ct) => throw new NotSupportedException();
        public Task<ScoreJob[]> FindPagesAsync(Guid id,CancellationToken ct) => throw new NotSupportedException();
        public Task<PageJobView[]> PageViewsAsync(Guid id,CancellationToken ct) => throw new NotSupportedException();
        public void Add(ScoreJob job) => Jobs.Add(job);
        public void Add(ScoreRevision revision) => throw new NotSupportedException();
        public Task SaveAsync(CancellationToken ct) => Task.CompletedTask;
        public void Clear() { }
    }
}
