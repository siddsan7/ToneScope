// Pinned CallbackProbe cost sample. ab.py builds this once per header revision.
// Usage: bench <logical-cpu> <iterations>
// Prints: efficiency_class enabled_scope_ns record_only_ns
#define NOMINMAX
#include <windows.h>
#include "CallbackProbe.h"
#include <cstdio>
#include <cstdlib>
#include <vector>

static int efficiencyClass(unsigned cpu) {
    DWORD bytes = 0;
    GetLogicalProcessorInformationEx(RelationProcessorCore, nullptr, &bytes);
    std::vector<char> buffer(bytes);
    if (!GetLogicalProcessorInformationEx(RelationProcessorCore,
            reinterpret_cast<SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX*>(buffer.data()), &bytes))
        return -1;
    for (DWORD at = 0; at < bytes;) {
        const auto* entry = reinterpret_cast<SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX*>(buffer.data() + at);
        if (entry->Processor.GroupMask[0].Mask & (KAFFINITY{1} << cpu))
            return entry->Processor.EfficiencyClass;
        at += entry->Size;
    }
    return -1;
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    const auto cpu = static_cast<unsigned>(std::strtoul(argv[1], nullptr, 10));
    const auto iterations = static_cast<unsigned>(std::strtoul(argv[2], nullptr, 10));
    if (cpu >= 64 || iterations == 0 || !SetThreadAffinityMask(GetCurrentThread(), DWORD_PTR{1} << cpu)
        || !SetPriorityClass(GetCurrentProcess(), HIGH_PRIORITY_CLASS)
        || !SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST))
        return 3;

    using Probe = tonescope::desktop::CallbackProbe;
    (void)Probe::calibrate(iterations); // Warm caches and let the core clock up.
    const auto enabled = Probe::calibrate(iterations).enabledScopeAverageNs;

    // Bookkeeping only, with every sample above half the period, so that the
    // half-period increment executes. The clock reads in calibrate() hide it.
    Probe probe;
    probe.setEnabled(true);
    volatile std::uint64_t elapsed = 600, period = 1000;
    const auto started = Probe::Clock::now();
    for (unsigned i = 0; i < iterations; ++i) probe.recordElapsed(elapsed, period);
    const auto ended = Probe::Clock::now();
    if (probe.snapshot().count != iterations) return 4;

    std::printf("%d %.4f %.4f\n", efficiencyClass(cpu), enabled,
                static_cast<double>(std::chrono::duration_cast<std::chrono::nanoseconds>(ended - started).count()) / iterations);
    return 0;
}
