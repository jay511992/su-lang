#include "other.h"
#include "bytes.h"
#include "numeric.h"
#include "file.h"
#include "text.h"
#include "datetime.h"
#include "environment.h"
#include "disk.h"
#include "debug.h"
#include "system.h"
#include "network.h"

#include <any>
#include <cmath>
#include <filesystem>
#include <iostream>
#include <stdexcept>

namespace {
void require(bool value, const char *message) {
  if (!value) {
    throw std::runtime_error(message);
  }
}
} // namespace

int main() {
  try {
    require(CoreTextLength("A中B") == 3, "text length");
    require(CoreTextLeft("A中B", 2) == "A中", "text left");
    require(CoreTextRight("A中B", 2) == "中B", "text right");
    require(CoreTextMid("甲乙丙", 2, 1) == "乙", "text mid");
    require(CoreFindText("AbCd", "bc", 1, true) == 2, "find text");
    require(CoreToHalfWidth(CoreToFullWidth("A 1")) == "A 1", "width");
    require(CoreUtf16ToText(CoreTextToUtf16("核心😀")) == "核心😀",
            "utf16");

    sulang::core::ByteArray bytes(8, 0);
    require(CoreWriteInt32(bytes, 2, 0x12345678, false), "write int");
    require(CoreReadInt32(bytes, 2, false) == 0x12345678, "read int");
    require(CoreFindBinary({1, 2, 3, 2}, {2, 3}, 1) == 2, "find binary");

    require(CoreParseHex("0x20") == 32, "parse hex");
    require(CoreParseBinary("10101") == 21, "parse binary");
    require(CoreToInt(std::any(std::string("42"))) == 42, "to int");
    require(CoreReverseIntBytes(0x12345678) == 0x78563412, "reverse bytes");
    require(CoreFormatNumber(1234.56L, 1, true) == "1,234.6",
            "format number");

    const auto time = CoreMakeTime(2024, 2, 29, 12, 34, 56);
    require(CoreYear(time) == 2024 && CoreMonth(time) == 2 &&
                CoreDay(time) == 29,
            "time parts");
    require(CoreHour(time) == 12 && CoreMinute(time) == 34 &&
                CoreSecond(time) == 56,
            "clock parts");
    require(CoreTimePart(time, 6) == 12 && CoreTimePart(time, 7) == 34 &&
                CoreTimePart(time, 8) == 56,
            "generic clock parts");
    require(CoreTimePart(time, 10) == 60, "day of year");
    require(CoreDaysInMonth(2024, 2) == 29, "leap year");
    require(CoreTimeToText(time, 1) == "2024-02-29 12:34:56",
            "full time format");
    require(CoreTimeToText(time, 2) == "2024-02-29", "date format");
    require(CoreTimeToText(time, 3) == "12:34:56", "clock format");
    require(CoreHour(CoreChangeTime(time, 6, 2)) == 14, "add hours");
    require(CoreMinute(CoreChangeTime(time, 7, 3)) == 37, "add minutes");
    require(CoreSecond(CoreChangeTime(time, 8, 4)) == 0, "add seconds");
    require(CoreTimeDifference(CoreChangeTime(time, 6, 2), time, 6) == 2,
            "time difference");
    const auto clock = CoreClockPart(time);
    require(CoreYear(clock) == 2000 && CoreMonth(clock) == 1 &&
                CoreDay(clock) == 1,
            "clock base date");

    require(CoreSetEnvironment("SULANG_CORE_TEST", "测试值"),
            "set environment");
    require(CoreGetEnvironment("SULANG_CORE_TEST") == "测试值",
            "get environment");
    require(!CoreWorkingDirectory().empty(), "working directory");
    require(!CoreExecutablePath().empty(), "executable path");

    const auto test_root =
        std::filesystem::temp_directory_path() / "sulang_core_support_runtime";
    std::filesystem::remove_all(test_root);
    require(CoreCreateDirectory(test_root.string()), "create directory");
    const auto file = (test_root / "data.bin").string();
    require(CoreWriteWholeFile(file, {1, 2, 3, 4}), "write whole file");
    require(CoreReadWholeFile(file) == sulang::core::ByteArray({1, 2, 3, 4}),
            "read whole file");
    require(CoreFileLength(file) == 4, "file length");
    require(CoreFileAttributes(file) >= 0, "file attributes");
    require(CoreSetFileAttributes(file, 1 | 32), "set file attributes");
    require((CoreFileAttributes(file) & 1) != 0, "readonly attribute");
    require(CoreSetFileAttributes(file, 32), "clear readonly attribute");

    const auto handle = CoreOpenFile(file, 3, 1);
    require(handle > 0, "open file");
    require(CoreSeekFileBegin(handle), "seek begin");
    require(CoreReadBinary(handle, 4) ==
                sulang::core::ByteArray({1, 2, 3, 4}),
            "handle read");
    require(CoreOpenedFileLength(handle) == 4, "opened length");
    CoreCloseFile(handle);
    const auto exclusive = CoreOpenFile(file, 3, 4);
    require(exclusive > 0, "exclusive open");
    require(CoreOpenFile(file, 1, 1) == 0, "exclusive sharing");
    CoreCloseFile(exclusive);
    const auto shared_first = CoreOpenFile(file, 1, 1);
    const auto shared_second = CoreOpenFile(file, 1, 1);
    require(shared_first > 0 && shared_second > 0, "unrestricted sharing");
    CoreCloseFile(shared_first);
    CoreCloseFile(shared_second);
    require(CoreDeleteFile(file), "delete file");
    require(CoreRemoveDirectory(test_root.string()), "remove directory");

    require(!CoreHostName().empty(), "host name");
    require(!CoreHostNameToIp("localhost").empty(), "resolve localhost");
    CoreAssert(true);
    require(CoreDataTypeSize(3) == 4, "type size");
    require(CoreRgb(255, 0, 0) == 255, "rgb");
    require(std::fabs(CoreLibraryVersion() - 1.0L) < 0.0001L, "version");
    require(CoreOperatingSystem() == 1, "operating system");
    require(CoreTickCount() >= 0, "tick count");
    require(CoreUnifiedTextLength("中", true) == 2, "unified text length");

    std::cout << "core support runtime tests passed\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 2;
  }
}
