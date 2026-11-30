#pragma once
#include <juce_core/juce_core.h>
#include <tonescope/Engine.h>
#include <tonescope/ParameterState.h>
#include <map>
#include <cmath>
#include <stdexcept>
#include <vector>
namespace tonescope::session {
using namespace juce;
// Schema 2: attackMs/releaseMs are the overall 63.2% gain step response
// including the 10 ms RMS detector, with minimums 7.5 ms and 25 ms.
// Schema 1 (written before that change) migrates: finite numeric attackMs
// below 7.5 or releaseMs below 25 are raised to the minimum and reported; all
// other values are kept, so in-range schema-1 timing now responds faster than
// it did when saved. Malformed values are left for the loader to reject.
// Unknown versions are rejected rather than guessed. Live UI/assistant edits
// never pass through this migration and keep strict range validation.
constexpr int currentSchemaVersion = 2;
struct ParameterMigration { String key; double from = 0, to = 0; };
struct SessionMigration {
    int fromVersion = currentSchemaVersion;
    std::vector<ParameterMigration> clamped, kept; // kept: in-range saved timing, unchanged
    bool migrated() const { return fromVersion != currentSchemaVersion; }
    static String ms(double value) { return String(value, 3).trimCharactersAtEnd("0").trimCharactersAtEnd(".") + " ms"; }
    String notice() const {
        if (!migrated()) return {};
        String text = "Session saved with schema " + String(fromVersion) + " was migrated to schema " + String(currentSchemaVersion) + ".";
        for (const auto& change : clamped)
            text << " " << change.key << " " << ms(change.from) << " was raised to " << ms(change.to) << ", the new minimum.";
        for (const auto& value : kept)
            text << " " << value.key << " " << ms(value.from) << " was kept.";
        text << " Attack and release now mean the overall response including the 10 ms detector, so saved timing responds faster than before.";
        return text;
    }
};
inline var migrateDocument(var document, SessionMigration* report = nullptr) {
    if(!document.isObject()||!document["schema_version"].isInt()) throw std::runtime_error("Unsupported session schema_version; known: 1 (migrated), 2");
    const int version=int(document["schema_version"]);
    if(version!=1&&version!=currentSchemaVersion) throw std::runtime_error("Unsupported session schema_version; known: 1 (migrated), 2");
    SessionMigration migration; migration.fromVersion=version;
    if(version==1) {
        document=JSON::parse(JSON::toString(document));
        document.getDynamicObject()->setProperty("schema_version",currentSchemaVersion);
        if(auto* values=document["parameters"].getDynamicObject()) {
            for(auto [key,minimum]:{std::pair<const char*,double>{"attackMs",7.5},{"releaseMs",25.}}) {
                auto value=values->getProperty(key);
                if(!(value.isDouble()||value.isInt()||value.isInt64())||!std::isfinite(double(value))) continue;
                if(double(value)<minimum) {
                    migration.clamped.push_back({key,double(value),minimum});
                    values->setProperty(key,minimum);
                } else migration.kept.push_back({key,double(value),double(value)});
            }
        }
    }
    if(report) *report=migration;
    return document;
}
class ParameterHistory {
public:
    void reset(const Parameters& p){current=p;undoStates.clear();redoStates.clear();}
    bool commit(const Parameters& p){if(hashParameters(p)==hashParameters(current))return false;undoStates.push_back(current);if(undoStates.size()>128)undoStates.erase(undoStates.begin());current=p;redoStates.clear();return true;}
    bool undo(Parameters& p){if(undoStates.empty())return false;redoStates.push_back(current);current=undoStates.back();undoStates.pop_back();p=current;return true;}
    bool redo(Parameters& p){if(redoStates.empty())return false;undoStates.push_back(current);current=redoStates.back();redoStates.pop_back();p=current;return true;}
    bool canUndo()const{return !undoStates.empty();}bool canRedo()const{return !redoStates.empty();}
private:
    Parameters current;std::vector<Parameters> undoStates,redoStates;
};
inline Parameters loadParametersDocument(var document, SessionMigration* report = nullptr) {
    document=migrateDocument(document, report);
    auto* root = document.getDynamicObject();
    if (!root || !document["schema_version"].isInt() || int(document["schema_version"]) != currentSchemaVersion) throw std::runtime_error("Unsupported session schema_version");
    for (const auto& p : root->getProperties())
        if (p.name != Identifier("schema_version") && p.name != Identifier("parameters") && p.name != Identifier("source") && p.name != Identifier("ui") && p.name != Identifier("source_sha256")) throw std::runtime_error("Unknown session field");
    if(root->hasProperty("source") && (!document["source"].isString() || document["source"].toString().length()>32768)) throw std::runtime_error("Session source must be a bounded string");
    if(root->hasProperty("source_sha256")) {
        auto digest=document["source_sha256"];
        if(!digest.isString() || digest.toString().length()!=64 || !digest.toString().containsOnly("0123456789abcdef")) throw std::runtime_error("Invalid source SHA256");
    }
    if(root->hasProperty("ui")) {
        auto* ui=document["ui"].getDynamicObject();
        if(!ui) throw std::runtime_error("Session ui must be an object");
        double first=0,last=1;
        for(const auto& field:ui->getProperties()) {
            auto key=field.name.toString();
            if(key=="selection_start" || key=="selection_end") {
                if(!(field.value.isDouble() || field.value.isInt() || field.value.isInt64()) || !std::isfinite(double(field.value)) || double(field.value)<0 || double(field.value)>1) throw std::runtime_error("Invalid selection fraction");
                if(key=="selection_start") first=double(field.value); else last=double(field.value);
            } else if(key=="band") {
                if(!field.value.isInt()||int(field.value)<0||int(field.value)>3)throw std::runtime_error("Invalid audition band");
            } else if(key=="audition") {
                if(!field.value.isString() || (field.value.toString()!="dry" && field.value.toString()!="wet" && field.value.toString()!="residual")) throw std::runtime_error("Invalid audition mode");
            } else if(key=="rms_match") { if(!field.value.isBool()) throw std::runtime_error("Invalid RMS match flag"); }
            else throw std::runtime_error("Unknown ui field");
        }
        if(first>=last) throw std::runtime_error("Selection start must precede end");
    }
    Parameters result;
    auto* values = document["parameters"].getDynamicObject();
    if (!values) throw std::runtime_error("Session parameters must be an object");
    const std::map<std::string, float Parameters::*> numeric {
        {"inputDb", &Parameters::inputDb}, {"thresholdDb", &Parameters::thresholdDb}, {"ratio", &Parameters::ratio},
        {"attackMs", &Parameters::attackMs}, {"releaseMs", &Parameters::releaseMs}, {"kneeDb", &Parameters::kneeDb},
        {"makeupDb", &Parameters::makeupDb}, {"lowDb", &Parameters::lowDb}, {"midDb", &Parameters::midDb},
        {"highDb", &Parameters::highDb}, {"midHz", &Parameters::midHz}, {"midQ", &Parameters::midQ},
        {"driveDb", &Parameters::driveDb}, {"toneHz", &Parameters::toneHz}, {"outputDb", &Parameters::outputDb},
        {"crossoverLowHz", &Parameters::crossoverLowHz}, {"crossoverHighHz", &Parameters::crossoverHighHz}
    };
    const std::map<std::string, bool Parameters::*> boolean {
        {"compressor", &Parameters::compressor}, {"equalizer", &Parameters::equalizer}, {"drive", &Parameters::drive}, {"multiband", &Parameters::multiband}
    };
    for (const auto& prop : values->getProperties()) {
        auto key = prop.name.toString().toStdString();
        if (auto it = numeric.find(key); it != numeric.end()) {
            if (!(prop.value.isDouble() || prop.value.isInt() || prop.value.isInt64()) || !std::isfinite(double(prop.value))) throw std::runtime_error("Parameter must be finite numeric");
            result.*(it->second) = float(double(prop.value));
        } else if (auto bit = boolean.find(key); bit != boolean.end()) {
            if (!prop.value.isBool()) throw std::runtime_error("Bypass parameter must be boolean");
            result.*(bit->second) = bool(prop.value);
        } else if (key == "oversampling") {
            if(!prop.value.isInt() || (int(prop.value)!=1 && int(prop.value)!=2 && int(prop.value)!=4)) throw std::runtime_error("Oversampling must be 1, 2 or 4");
            result.oversampling=int(prop.value);
        } else if (key == "order") {
            auto* a = prop.value.getArray();
            if (!a || a->size() != 3) throw std::runtime_error("Order must contain three stage IDs");
            for (int i=0; i<3; ++i) {
                if (!a->getReference(i).isInt()) throw std::runtime_error("Stage IDs must be integers");
                result.order[static_cast<size_t>(i)] = int(a->getReference(i));
            }
        } else throw std::runtime_error("Unknown parameter: " + key);
    }
    return result;
}
inline var readSessionDocument(const File& file) {
    if(!file.existsAsFile()||file.getSize()>5*1024*1024)throw std::runtime_error("Session missing or exceeds 5 MiB");
    var document;if(JSON::parse(file.loadFileAsString(),document).failed())throw std::runtime_error("Invalid session JSON");
    return document;
}
inline Parameters loadParameters(const File& file, SessionMigration* report = nullptr) {
    return loadParametersDocument(readSessionDocument(file), report);
}
}
