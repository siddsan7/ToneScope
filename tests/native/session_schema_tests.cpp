#include <tonescope/Session.h>
#include <iostream>
#include <iterator>
#include <string>

int main() {
    struct Case { const char* name; const char* json; bool accepted; };
    const Case cases[] {
        {"schema-1", R"({"schema_version":1,"parameters":{}})", true},
        {"schema-2", R"({"schema_version":2,"parameters":{}})", true},
        {"schema-3", R"({"schema_version":3,"parameters":{}})", false},
        {"schema-99", R"({"schema_version":99,"parameters":{}})", false},
        {"schema-0", R"({"schema_version":0,"parameters":{}})", false},
        {"schema-float", R"({"schema_version":1.0,"parameters":{}})", false},
        {"schema-missing", R"({"parameters":{}})", false},
        // Schema 1 predates overall-response timing: finite low values clamp.
        {"legacy-fast", R"({"schema_version":1,"parameters":{"attackMs":0.1,"releaseMs":10}})", true},
        {"legacy-in-range", R"({"schema_version":1,"parameters":{"attackMs":10,"releaseMs":150}})", true},
        // Current files stay strict; malformed legacy values are not clamped.
        {"current-below-minimum", R"({"schema_version":2,"parameters":{"attackMs":0.1}})", false},
        {"current-release-below-minimum", R"({"schema_version":2,"parameters":{"releaseMs":10}})", false},
        {"legacy-string", R"({"schema_version":1,"parameters":{"attackMs":"0.1"}})", false},
        {"legacy-null", R"({"schema_version":1,"parameters":{"releaseMs":null}})", false},
        {"legacy-bool", R"({"schema_version":1,"parameters":{"attackMs":true}})", false},
        {"legacy-array", R"({"schema_version":1,"parameters":{"attackMs":[0.1]}})", false},
        {"legacy-infinite", R"({"schema_version":1,"parameters":{"releaseMs":1e999}})", false},
        {"legacy-nan", R"({"schema_version":1,"parameters":{"attackMs":NaN}})", false},
        {"legacy-above-maximum", R"({"schema_version":1,"parameters":{"attackMs":101}})", false},
    };
    int failures = 0;
    for (const auto& item : cases) {
        bool accepted = false;
        std::string reason;
        try {
            juce::var document;
            if (juce::JSON::parse(item.json, document).failed())
                throw std::runtime_error("test JSON did not parse");
            const auto parameters = tonescope::session::loadParametersDocument(document);
            // Exercise the real core parameter contract as well as the loader.
            if (!tonescope::validate(parameters, 48000, reason))
                throw std::runtime_error("loaded parameters invalid: " + reason);
            accepted = true;
        } catch (const std::exception& error) { reason = error.what(); }
        const bool passed = accepted == item.accepted;
        std::cout << item.name << " expected=" << (item.accepted ? "accept" : "reject")
                  << " actual=" << (accepted ? "accept" : "reject")
                  << " result=" << (passed ? "pass" : "FAIL") << " reason=" << reason << '\n';
        failures += passed ? 0 : 1;
    }
    auto check = [&](bool ok, const char* name) {
        std::cout << name << " result=" << (ok ? "pass" : "FAIL") << '\n';
        failures += ok ? 0 : 1;
    };
    {
        tonescope::session::SessionMigration report;
        const auto p = tonescope::session::loadParametersDocument(
            juce::JSON::parse(R"({"schema_version":1,"parameters":{"attackMs":0.1,"releaseMs":10,"ratio":3}})"), &report);
        const auto notice = report.notice();
        check(p.attackMs == 7.5f && p.releaseMs == 25.f && p.ratio == 3.f, "legacy-fast-clamps-to-minimum-and-keeps-other-values");
        check(report.fromVersion == 1 && report.clamped.size() == 2 && report.kept.empty(), "legacy-fast-reports-both-clamps");
        check(notice.contains("attackMs 0.1 ms was raised to 7.5 ms") && notice.contains("releaseMs 10 ms was raised to 25 ms")
              && notice.contains("schema 1") && notice.contains("responds faster"), "legacy-fast-notice-names-parameter-and-values");
    }
    {
        tonescope::session::SessionMigration report;
        const auto p = tonescope::session::loadParametersDocument(
            juce::JSON::parse(R"({"schema_version":1,"parameters":{"attackMs":10,"releaseMs":150}})"), &report);
        check(p.attackMs == 10.f && p.releaseMs == 150.f && report.clamped.empty() && report.kept.size() == 2, "legacy-in-range-unchanged");
        check(report.notice().contains("attackMs 10 ms was kept") && report.notice().contains("responds faster"),
              "legacy-in-range-notice-explains-new-meaning");
    }
    {
        tonescope::session::SessionMigration report;
        const auto migrated = tonescope::session::migrateDocument(
            juce::JSON::parse(R"({"schema_version":1,"parameters":{"attackMs":0.1}})"), &report);
        tonescope::session::SessionMigration again;
        tonescope::session::loadParametersDocument(migrated, &again);
        check(int(migrated["schema_version"]) == tonescope::session::currentSchemaVersion && !again.migrated() && again.notice().isEmpty(),
              "migrated-document-is-current-and-not-migrated-again");
        tonescope::session::SessionMigration current;
        tonescope::session::loadParametersDocument(juce::JSON::parse(R"({"schema_version":2,"parameters":{"attackMs":10}})"), &current);
        check(!current.migrated() && current.notice().isEmpty(), "current-schema-has-no-notice");
    }
    std::cout << "schema_cases=" << std::size(cases) << " failures=" << failures << '\n';
    return failures == 0 ? 0 : 1;
}
