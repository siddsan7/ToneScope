#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <vector>

// Offline discontinuity detection for a recorded steady test tone. The tone must
// repeat every `period` recorded samples. A linear or distorting chain keeps that
// repetition once settled, so a sample that differs from the one a period earlier
// marks a dropped, repeated, inserted or corrupted block. A gap shorter than a
// period of near-silence is caught by the same comparison; a longer one by level.
// Blind spot: a clean splice that removes or repeats an exact multiple of the
// period. The default period, 97, divides no common audio block size.
namespace tonescope::loopback {

struct Settings {
    double sampleRate = 48000;
    std::size_t period = 97;
    double threshold = 0.03;      // Residual limit as a fraction of the tone peak.
    double settleSeconds = 1;     // Ignored at the start of the recording.
    double learnSeconds = 1;      // Establishes the tone peak and must be clean.
    double mergeSeconds = 0.1;    // Anomalies closer than this are one event.
    double minimumPeak = 0.01;    // A quieter channel is treated as unconnected.
};

struct Event {
    std::uint64_t firstSample = 0, lastSample = 0;
    double worstResidual = 0;     // Fraction of the tone peak.
    bool silence = false;
};

class ChannelDetector {
public:
    static constexpr std::size_t maximumEvents = 10000;

    explicit ChannelDetector(const Settings& value) : settings(value), history(value.period, 0.f) {
        if (!(settings.sampleRate > 0) || settings.period < 8 || !(settings.threshold > 0)
            || !(settings.settleSeconds >= 0) || !(settings.learnSeconds > 0))
            throw std::invalid_argument("invalid detector settings");
        settleEnd = samples(settings.settleSeconds);
        learnEnd = settleEnd + std::max<std::uint64_t>(samples(settings.learnSeconds), 2 * settings.period);
        mergeSamples = samples(settings.mergeSeconds);
    }

    void push(float sample) {
        const auto slot = static_cast<std::size_t>(position % settings.period);
        const auto previous = history[slot];
        history[slot] = sample;
        const auto magnitude = std::fabs(static_cast<double>(sample));
        const auto difference = std::fabs(static_cast<double>(sample) - previous);

        if (position >= settleEnd && position < learnEnd) {
            peak = std::max(peak, magnitude);
            if (position >= settleEnd + settings.period) learnResidual = std::max(learnResidual, difference);
            lastLoud = position;
        } else if (position >= learnEnd) {
            if (magnitude >= 0.5 * peak) lastLoud = position;
            const bool silent = position - lastLoud > settings.period;
            const auto ratio = peak > 0 ? difference / peak : 0;
            if (silent || ratio > settings.threshold) record(ratio, silent);
        }
        ++position;
    }

    // False when the learning window cannot serve as a reference: too short, too
    // quiet, or not repeating at the expected period.
    bool usable() const {
        return position > learnEnd && peak >= settings.minimumPeak && learnResidual <= settings.threshold * peak;
    }
    double tonePeak() const { return peak; }
    double learningResidual() const { return peak > 0 ? learnResidual / peak : 0; }
    const std::vector<Event>& events() const { return found; }
    bool truncated() const { return overflow; }
    std::uint64_t analyzedSamples() const { return position > learnEnd ? position - learnEnd : 0; }

private:
    std::uint64_t samples(double seconds) const {
        return static_cast<std::uint64_t>(seconds * settings.sampleRate);
    }
    void record(double ratio, bool silent) {
        if (!found.empty() && position - found.back().lastSample <= mergeSamples) {
            auto& event = found.back();
            event.lastSample = position;
            event.worstResidual = std::max(event.worstResidual, ratio);
            event.silence = event.silence || silent;
        } else if (found.size() < maximumEvents) {
            found.push_back({position, position, ratio, silent});
        } else {
            overflow = true;
        }
    }

    Settings settings;
    std::vector<float> history;
    std::vector<Event> found;
    std::uint64_t position = 0, settleEnd = 0, learnEnd = 0, mergeSamples = 0, lastLoud = 0;
    double peak = 0, learnResidual = 0;
    bool overflow = false;
};

// A return event is "shared" when the reference shows one at the same moment or
// up to maximumLag earlier (the round trip): the stimulus source or the recorder
// is implicated, not only the path through the interface and application.
inline bool sharedWithReference(const Event& returned, const std::vector<Event>& reference,
                                std::uint64_t maximumLag, std::uint64_t slack) {
    return std::any_of(reference.begin(), reference.end(), [&](const Event& source) {
        return returned.firstSample + slack >= source.firstSample
            && returned.firstSample <= source.lastSample + maximumLag;
    });
}

} // namespace tonescope::loopback
