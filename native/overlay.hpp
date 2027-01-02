#pragma once
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d9.h>
#include <string>
// Called only for the verified private game copy, never from DllMain.
bool InstallMenuOverlay(IDirect3D9* api, const std::wstring& session_dir);

using GiurollDesyncQuery=bool(__cdecl*)();
void SetGiurollDesyncQuery(GiurollDesyncQuery query);

#include "game_input.hpp"
bool ConfigureSharedOverlay(const std::wstring& session_dir);
void AttachSharedDevice();
void BeginMenuRoot(bool new_session);
void LeaveMenuRoot();
bool ProcessMenuInput(const sokurank::GameInput& input,bool valid);
bool SuppressNativeMenuRender();
bool DrawNativeMenuFallback();
void CaptureNativeMenuFallback();
void ConfirmMenuHooksInstalled();
bool MenuHooksIntact();

void ApplyDisplayPreference();

void SetGiurollSettingsModule(HMODULE mod);
