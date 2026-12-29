using System.Text.Json;
using MusicRecognition.Domain.Entities;
using MusicRecognition.Domain.Enums;
using MusicRecognition.Domain.Services;
using MusicRecognition.Domain.ValueObjects;

namespace MusicRecognition.Infrastructure.Recognition;

// 把辅助漏音扫描里高置信的候选自动并入识别快照：作为手工补录音符（负数 InterId、Manual=true），
// 复用统一的简谱换算、自动排版、修订合并与删除逻辑。低置信候选不在这里处理，
// 仍留在 warnings/artifact 中等待工作台人工确认。
public static class AuxiliaryNoteAdoption
{
    // 纯函数：不读文件、不改数据库。artifact 是 raw/auxiliary-note-candidates.json 的根对象。
    public static ScoreSnapshot Apply(ScoreSnapshot snapshot, JsonElement artifact)
    {
        if (artifact.ValueKind != JsonValueKind.Object
            || !string.Equals(Text(artifact, "status"), "ok", StringComparison.OrdinalIgnoreCase)
            || !artifact.TryGetProperty("candidates", out var candidates)
            || candidates.ValueKind != JsonValueKind.Array)
            return snapshot;

        var adopted = new List<Note>();
        // 手工音符编号从现有最小 InterId 继续递减；正常情况下引擎音符都是正数，自动补录从 -1 开始。
        var nextInterId = snapshot.Notes.Length == 0 ? 0 : Math.Min(0, snapshot.Notes.Min(note => note.InterId));
        foreach (var candidate in candidates.EnumerateArray())
        {
            if (candidate.ValueKind != JsonValueKind.Object) continue;
            if (!candidate.TryGetProperty("autoAdopted", out var auto) || auto.ValueKind != JsonValueKind.True) continue;
            var parsed = Parse(candidate, snapshot);
            if (parsed is null) continue;
            if (nextInterId == int.MinValue) break;
            nextInterId--;
            var (pitch, bounds, measure, part, staff, voice, system, staffInPart) = parsed.Value;
            adopted.Add(new Note(Guid.NewGuid(), nextInterId, measure, part, staff, voice, pitch, bounds,
                Numbering.Convert(pitch, measure, NumberingOptions.FixedC),
                System: system, Manual: true, StaffInPart: staffInPart));
        }
        return adopted.Count == 0 ? snapshot : snapshot with { Notes = [.. snapshot.Notes, .. adopted] };
    }

    private static (Pitch Pitch, Rect Bounds, int Measure, int Part, int Staff, int Voice, int? System, int StaffInPart)? Parse(
        JsonElement candidate, ScoreSnapshot snapshot)
    {
        if (!candidate.TryGetProperty("pitch", out var pitchElement) || pitchElement.ValueKind != JsonValueKind.Object) return null;
        if (!Enum.TryParse<Step>(Text(pitchElement, "step"), ignoreCase: false, out var step)) return null;
        if (!TryInt(pitchElement, "alter", out var alter) || !TryInt(pitchElement, "octave", out var octave)
            || alter is < -2 or > 2 || octave is < 0 or > 9) return null;
        if (!TryInt(candidate, "measure", out var measure) || measure < 1
            || !TryInt(candidate, "part", out var part) || part < 1
            || !TryInt(candidate, "staff", out var staff) || staff < 1
            || !TryInt(candidate, "voice", out var voice) || voice < 0) return null;
        var staffInPart = TryInt(candidate, "staffInPart", out var parsedStaffInPart) && parsedStaffInPart >= 0 ? parsedStaffInPart : 0;
        var system = TryInt(candidate, "system", out var parsedSystem) && parsedSystem >= 1 ? parsedSystem : (int?)null;
        if (!TryNumber(candidate, "x", out var centerX) || !TryNumber(candidate, "y", out var centerY)
            || !TryNumber(candidate, "w", out var width) || !TryNumber(candidate, "h", out var height)
            || width <= 0 || height <= 0 || width > snapshot.Width || height > snapshot.Height) return null;
        // 候选坐标是 Copisteria 符头框的中心点；领域 Note 的 Bounds 保存左上角坐标，与现有手工补录一致。
        var x = Math.Round(Math.Clamp(centerX - width / 2, 0, snapshot.Width - width), 2);
        var y = Math.Round(Math.Clamp(centerY - height / 2, 0, snapshot.Height - height), 2);
        return (new Pitch(step, alter, octave), new Rect(x, y, width, height), measure, part, staff, voice, system, staffInPart);
    }

    private static string Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? string.Empty : string.Empty;

    private static bool TryInt(JsonElement element, string name, out int value)
    {
        value = 0;
        return element.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.Number && item.TryGetInt32(out value);
    }

    private static bool TryNumber(JsonElement element, string name, out double value)
    {
        value = 0;
        return element.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.Number
            && item.TryGetDouble(out value) && double.IsFinite(value);
    }
}
