#pragma once
#include <string>
bool InstallConnectAdapter(const std::wstring& session_dir);

// Only queried on the game thread after dispatch.
std::string ActiveConnectRequest();
bool ObservedMenuRoot();
bool CurrentMenuRoot();
bool StrictMenuRoot();
