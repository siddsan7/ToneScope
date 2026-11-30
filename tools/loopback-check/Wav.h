#pragma once
#include <algorithm>
#include <bit>
#include <cstdint>
#include <cstring>
#include <functional>
#include <istream>
#include <stdexcept>
#include <vector>

// Streaming RIFF/WAVE reader for long soak recordings (the engine's reader loads
// the whole file and stops at 256 MiB and two channels). No RF64: under 4 GiB.
namespace tonescope::loopback {

struct WavInfo {
    std::uint32_t sampleRate = 0;
    unsigned channels = 0;
    std::uint64_t frames = 0;
};

// Calls onFrame once per frame with `channels` samples. Throws on malformed or
// truncated input so a cut-off recording can never read as a clean one.
inline WavInfo readWavFrames(std::istream& input, const std::function<void(const WavInfo&)>& onFormat,
                             const std::function<void(const float*)>& onFrame) {
    auto fail = [](const char* reason) { throw std::runtime_error(reason); };
    auto read = [&](void* into, std::size_t bytes) {
        if (!input.read(static_cast<char*>(into), static_cast<std::streamsize>(bytes))) fail("truncated WAV file");
    };
    auto number = [](const unsigned char* at, unsigned bytes) {
        std::uint32_t value = 0;
        for (unsigned i = 0; i < bytes; ++i) value |= std::uint32_t(at[i]) << (8 * i);
        return value;
    };

    unsigned char header[12];
    read(header, 12);
    if (std::memcmp(header, "RIFF", 4) || std::memcmp(header + 8, "WAVE", 4)) fail("not a RIFF/WAVE file");
    WavInfo info;
    unsigned format = 0, bits = 0, align = 0;
    for (;;) {
        unsigned char chunk[8];
        read(chunk, 8);
        const std::uint32_t size = number(chunk + 4, 4);
        if (!std::memcmp(chunk, "data", 4)) {
            if (!info.channels) fail("WAV data precedes format");
            if (size == 0 || size % align) fail("empty or partial WAV data");
            info.frames = size / align;
            onFormat(info);
            std::vector<unsigned char> block(std::size_t(align) * 4096);
            std::vector<float> frame(info.channels);
            for (std::uint64_t remaining = info.frames; remaining;) {
                const auto count = static_cast<std::size_t>(std::min<std::uint64_t>(remaining, 4096));
                read(block.data(), count * align);
                for (std::size_t n = 0; n < count; ++n) {
                    for (unsigned c = 0; c < info.channels; ++c) {
                        const auto* at = block.data() + n * align + c * (bits / 8);
                        const auto raw = number(at, bits / 8);
                        if (format == 3) frame[c] = std::bit_cast<float>(raw);
                        else frame[c] = static_cast<float>(
                            static_cast<std::int32_t>(raw << (32 - bits)) / 2147483648.0);
                    }
                    onFrame(frame.data());
                }
                remaining -= count;
            }
            return info;
        }
        std::vector<unsigned char> body;
        if (!std::memcmp(chunk, "fmt ", 4)) {
            if (size < 16 || size > 64) fail("unsupported WAV format chunk");
            body.resize(size + (size & 1u));
            read(body.data(), body.size());
            format = number(body.data(), 2);
            if (format == 0xfffe && size >= 40) format = number(body.data() + 24, 2); // Extensible subformat.
            info.channels = number(body.data() + 2, 2);
            info.sampleRate = number(body.data() + 4, 4);
            align = number(body.data() + 12, 2);
            bits = number(body.data() + 14, 2);
            const bool pcm = format == 1 && (bits == 16 || bits == 24 || bits == 32);
            if ((!pcm && !(format == 3 && bits == 32)) || info.channels < 1 || info.channels > 64
                || info.sampleRate < 8000 || align != info.channels * (bits / 8))
                fail("unsupported or inconsistent WAV format");
        } else if (!input.ignore(static_cast<std::streamsize>(size) + (size & 1u))) {
            fail("truncated WAV file");
        }
    }
}

} // namespace tonescope::loopback
