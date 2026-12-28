#include <iostream>
#include <string>
#include <string_view>

#include "protocol.hpp"

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    constexpr std::string_view kBlank = " \t\r\n";
    for (std::string raw; std::getline(std::cin, raw);) {
        const std::string_view text = raw;
        const std::size_t first = text.find_first_not_of(kBlank);
        if (first == std::string_view::npos || text[first] == '#') continue;
        const std::size_t last = text.find_last_not_of(kBlank);
        std::cout << handle(text.substr(first, last - first + 1)) << '\n';
    }
}
