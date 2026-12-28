#pragma once

#include <string>
#include <string_view>

// Answers one request line that is neither blank nor a comment.
std::string handle(std::string_view line);
