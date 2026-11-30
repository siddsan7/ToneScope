// loopback_check <recording.wav> [--reference N] [--return N] [--period SAMPLES]
//                [--threshold FRACTION] [--settle SECONDS] [--max-lag SECONDS]
// Channels count from 1. Prints JSON. Exit 0: no events; 1: events found;
// 2: the recording cannot be judged.
#include "LoopbackCheck.h"
#include "Wav.h"
#include <cstdio>
#include <fstream>
#include <iostream>
#include <memory>
#include <string>

int main(int argc, char** argv) {
    using namespace tonescope::loopback;
    try {
        if (argc < 2 || argc % 2 != 0)
            throw std::invalid_argument("usage: loopback_check recording.wav [--option value]...");
        Settings settings;
        unsigned referenceChannel = 1, returnChannel = 2;
        double maximumLag = 0.1;
        for (int i = 2; i < argc; i += 2) {
            const std::string option = argv[i];
            const double value = std::stod(argv[i + 1]);
            if (!(value >= 0 && value <= 1e6)) throw std::invalid_argument("option value out of range: " + option);
            if (option == "--reference") referenceChannel = static_cast<unsigned>(value);
            else if (option == "--return") returnChannel = static_cast<unsigned>(value);
            else if (option == "--period") settings.period = static_cast<std::size_t>(value);
            else if (option == "--threshold") settings.threshold = value;
            else if (option == "--settle") settings.settleSeconds = value;
            else if (option == "--max-lag") maximumLag = value;
            else throw std::invalid_argument("unknown option: " + option);
        }

        std::ifstream input(argv[1], std::ios::binary);
        if (!input) throw std::runtime_error("cannot open recording");
        std::unique_ptr<ChannelDetector> reference, returned;
        const auto info = readWavFrames(input,
            [&](const WavInfo& format) {
                if (referenceChannel < 1 || returnChannel < 1 || referenceChannel == returnChannel
                    || referenceChannel > format.channels || returnChannel > format.channels)
                    throw std::invalid_argument("reference and return must be two channels of the recording");
                settings.sampleRate = format.sampleRate;
                reference = std::make_unique<ChannelDetector>(settings);
                returned = std::make_unique<ChannelDetector>(settings);
            },
            [&](const float* frame) {
                if (!std::isfinite(frame[referenceChannel - 1]) || !std::isfinite(frame[returnChannel - 1]))
                    throw std::runtime_error("nonfinite sample in recording");
                reference->push(frame[referenceChannel - 1]);
                returned->push(frame[returnChannel - 1]);
            });

        const double rate = info.sampleRate;
        const auto lag = static_cast<std::uint64_t>(maximumLag * rate);
        const auto slack = static_cast<std::uint64_t>(0.005 * rate);
        std::size_t returnOnly = 0, shared = 0;
        for (const auto& event : returned->events())
            ++(sharedWithReference(event, reference->events(), lag, slack) ? shared : returnOnly);

        const bool usable = reference->usable() && returned->usable();
        const bool clean = reference->events().empty() && returned->events().empty();
        std::printf("{\n  \"usable\": %s,\n  \"sample_rate\": %u,\n  \"duration_seconds\": %.3f,\n"
                    "  \"analyzed_seconds\": %.3f,\n  \"period_samples\": %zu,\n  \"threshold\": %g,\n",
                    usable ? "true" : "false", info.sampleRate, info.frames / rate,
                    returned->analyzedSamples() / rate, settings.period, settings.threshold);
        std::printf("  \"return_only_events\": %zu,\n  \"shared_events\": %zu,\n  \"event_list_truncated\": %s",
                    returnOnly, shared, reference->truncated() || returned->truncated() ? "true" : "false");
        auto print = [&](const char* name, const ChannelDetector& channel, bool classify) {
            std::printf(",\n  \"%s\": {\"tone_peak\": %.6f, \"learning_residual\": %.6f, \"events\": [",
                        name, channel.tonePeak(), channel.learningResidual());
            const char* separator = "";
            for (const auto& event : channel.events()) {
                std::printf("%s\n    {\"start_seconds\": %.6f, \"end_seconds\": %.6f, \"worst_residual\": %.4f, \"silence\": %s",
                            separator, event.firstSample / rate, event.lastSample / rate, event.worstResidual,
                            event.silence ? "true" : "false");
                if (classify)
                    std::printf(", \"shared_with_reference\": %s",
                                sharedWithReference(event, reference->events(), lag, slack) ? "true" : "false");
                std::printf("}");
                separator = ",";
            }
            std::printf("]}");
        };
        print("reference", *reference, false);
        print("return", *returned, true);
        std::printf("\n}\n");
        return !usable ? 2 : clean ? 0 : 1;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 2;
    }
}
