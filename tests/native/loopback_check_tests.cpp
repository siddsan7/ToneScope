// Synthetic glitches only: no device or recording is involved.
#include "LoopbackCheck.h"
#include "Wav.h"
#include <bit>
#include <cmath>
#include <functional>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using namespace tonescope::loopback;

static void require(bool value, const std::string& reason) {
    if (!value) throw std::runtime_error(reason);
}

// Four seconds of a distorted tone with noise, offset and 100 ppm clock error.
static std::vector<float> tone(double clockError = 1e-4) {
    std::vector<float> samples(4 * 48000);
    std::uint32_t seed = 1;
    for (std::size_t n = 0; n < samples.size(); ++n) {
        const double phase = 6.283185307179586 * static_cast<double>(n) / (97 * (1 + clockError));
        seed = seed * 1664525u + 1013904223u;
        const double noise = (static_cast<double>(seed >> 16) / 32768.0 - 1) * 2e-4;
        samples[n] = static_cast<float>(0.5 * std::tanh(2 * std::sin(phase)) + 0.01 + noise);
    }
    return samples;
}

static ChannelDetector analyze(const std::vector<float>& samples) {
    ChannelDetector detector{Settings{}};
    for (auto sample : samples) detector.push(sample);
    return detector;
}

static constexpr std::size_t at = 3 * 48000;

static void requireOneEvent(const std::vector<float>& samples, const std::string& name, bool silence) {
    const auto detector = analyze(samples);
    require(detector.usable(), name + ": recording should be usable");
    require(detector.events().size() == 1, name + ": expected one event, got " + std::to_string(detector.events().size()));
    const auto& event = detector.events()[0];
    require(event.firstSample >= at && event.firstSample <= at + 97, name + ": wrong event position");
    require(event.silence == silence, name + ": wrong silence classification");
}

static std::string wav(const std::vector<float>& left, const std::vector<float>& right, int bits, bool extensible, bool floating = false) {
    std::string out;
    auto put = [&](std::uint32_t value, int bytes) {
        for (int i = 0; i < bytes; ++i) out += static_cast<char>(value >> (8 * i));
    };
    const std::uint32_t data = static_cast<std::uint32_t>(left.size() * 2 * (bits / 8));
    out += "RIFF"; put(0, 4); out += "WAVEfmt ";
    put(extensible ? 40 : 16, 4);
    put(extensible ? 0xfffe : floating ? 3 : 1, 2); put(2, 2); put(48000, 4); put(48000 * 2 * (bits / 8), 4);
    put(2 * (bits / 8), 2); put(bits, 2);
    if (extensible) { put(22, 2); put(bits, 2); put(3, 4); put(1, 2); out.append(14, '\0'); }
    out += "JUNK"; put(3, 4); out.append(4, '\0'); // Odd-sized chunk plus its pad byte.
    out += "data"; put(data, 4);
    for (std::size_t n = 0; n < left.size(); ++n)
        for (float sample : {left[n], right[n]})
            put(floating ? std::bit_cast<std::uint32_t>(sample)
                         : static_cast<std::uint32_t>(static_cast<std::int32_t>(std::lround(sample * std::pow(2.0, bits - 1)))), bits / 8);
    return out;
}

int main() {
    try {
        const auto clean = tone();
        require(analyze(clean).usable() && analyze(clean).events().empty(), "Clean tone has no events");
        require(analyze(tone(-1e-4)).events().empty(), "Opposite clock error has no events");

        // Block sizes a driver might drop, repeat or silence, plus single samples.
        for (std::size_t size : {1u, 64u, 128u, 256u, 441u, 480u, 512u, 960u}) {
            const auto label = std::to_string(size) + " samples";
            auto dropped = clean;
            dropped.erase(dropped.begin() + at, dropped.begin() + at + size);
            requireOneEvent(dropped, "dropped " + label, false);
            auto repeated = clean;
            repeated.insert(repeated.begin() + at, clean.begin() + at - size, clean.begin() + at);
            requireOneEvent(repeated, "repeated " + label, false);
        }
        for (std::size_t size : {64u, 97u * 4, 512u}) {
            auto silenced = clean;
            for (std::size_t n = at; n < at + size; ++n) silenced[n] = 0;
            requireOneEvent(silenced, "silenced " + std::to_string(size), size > 2 * 97);
        }
        auto click = clean;
        click[at] += 0.1f;
        requireOneEvent(click, "click", false);

        auto lost = clean;
        for (std::size_t n = at; n < lost.size(); ++n) lost[n] = 0;
        const auto dead = analyze(lost);
        require(dead.events().size() == 1 && dead.events()[0].silence && dead.events()[0].lastSample == lost.size() - 1,
                "A signal that never returns stays one open event to the end");

        const auto exact = tone(0);
        auto spliced = exact;
        spliced.erase(spliced.begin() + at, spliced.begin() + at + 97);
        require(analyze(spliced).events().empty(), "Documented blind spot: a clean splice of exactly one period");

        require(!analyze(std::vector<float>(clean.size(), 0.f)).usable(), "Silent input cannot be judged");
        require(!analyze(std::vector<float>(clean.begin(), clean.begin() + 48000)).usable(), "Short input cannot be judged");
        require(!analyze(tone(0.05)).usable(), "A tone at the wrong period cannot be judged");

        const std::vector<Event> source{{1000, 1100}};
        require(sharedWithReference({1000, 1100}, source, 4800, 240), "Same instant is shared");
        require(sharedWithReference({1700, 1800}, source, 4800, 240), "Round-trip delayed event is shared");
        require(!sharedWithReference({20000, 20100}, source, 4800, 240), "Distant event is return only");
        require(!sharedWithReference({100, 200}, source, 4800, 240), "An earlier return event is return only");

        auto gap = clean;
        for (std::size_t n = at; n < at + 256; ++n) gap[n] = 0;
        for (int bits : {16, 24, 32, 33}) { // 33 stands for 32-bit float.
            const bool floating = bits == 33;
            std::istringstream input(wav(clean, gap, floating ? 32 : bits, bits == 24, floating), std::ios::binary);
            ChannelDetector left{Settings{}}, right{Settings{}};
            const auto info = readWavFrames(input, [](const WavInfo&) {},
                [&](const float* frame) { left.push(frame[0]); right.push(frame[1]); });
            require(info.channels == 2 && info.sampleRate == 48000 && info.frames == clean.size(), "WAV shape");
            require(left.usable() && right.usable() && left.events().empty() && right.events().size() == 1,
                    "Glitch found only in its own channel at " + std::to_string(bits) + " bits");
        }
        auto cut = wav(clean, clean, 24, false);
        cut.resize(cut.size() - 1000);
        std::istringstream truncated(cut, std::ios::binary);
        bool rejected = false;
        try {
            readWavFrames(truncated, [](const WavInfo&) {}, [](const float*) {});
        } catch (const std::runtime_error&) {
            rejected = true;
        }
        require(rejected, "A truncated recording is rejected");

        std::cout << "loopback discontinuity checks passed on synthetic signals; no hardware recording analyzed\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
