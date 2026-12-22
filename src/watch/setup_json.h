#pragma once

#include <ArduinoJson.h>

#include <cstring>
#include <string_view>

namespace watch {

class SetupJsonReader {
public:
    SetupJsonReader(const char* body, size_t length) : remaining_(body, length) {}

    int read() {
        if (remaining_.empty()) return -1;
        const auto byte = static_cast<unsigned char>(remaining_.front());
        remaining_.remove_prefix(1);
        return byte;
    }

    size_t readBytes(char* buffer, size_t length) {
        if (length > remaining_.size()) length = remaining_.size();
        std::memcpy(buffer, remaining_.data(), length);
        remaining_.remove_prefix(length);
        return length;
    }

    bool has_only_whitespace() const {
        return remaining_.find_first_not_of(" \t\r\n") == std::string_view::npos;
    }

private:
    std::string_view remaining_;
};

inline bool parse_setup_json(const char* body, size_t length, JsonDocument& doc) {
    if (body == nullptr || length == 0) return false;
    SetupJsonReader reader(body, length);
    return !deserializeJson(doc, reader) && doc.is<JsonObject>() &&
           reader.has_only_whitespace();
}

}  // namespace watch
