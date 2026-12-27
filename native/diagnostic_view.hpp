#pragma once
#include <string>
#include <cwchar>
#include <cmath>
namespace sokurank {
inline std::wstring diagnostic_metric(const std::wstring& s,double max){
    if(s.empty()||s.size()>12)return L"未測定";
    for(auto c:s)if((c<L'0'||c>L'9')&&c!=L'.')return L"未測定";
    wchar_t* end=nullptr;double v=std::wcstod(s.c_str(),&end);
    return end!=s.c_str()&&!*end&&std::isfinite(v)&&v>=0&&v<=max?s:L"未測定";
}
inline const wchar_t* diagnostic_route(const std::wstring& s){
    if(s==L"direct")return L"P2P";
    if(s==L"relay")return L"リレー";
    if(s==L"direct_lan")return L"LAN";
    return L"未確定";
}
inline const wchar_t* diagnostic_coordinator(const std::wstring& s){
    if(s==L"ready")return L"接続済み";
    if(s==L"connecting")return L"接続中";
    if(s==L"reconnecting")return L"再接続中";
    if(s==L"unavailable")return L"接続不可";
    return L"未確認";
}
inline const wchar_t* diagnostic_issue(const std::wstring& s){
    if(s==L"action_rejected")return L"操作が受理されませんでした";
    if(s==L"probe_failed")return L"通信品質測定に失敗";
    if(s==L"native_request_failed"||s==L"native_rejected")return L"ゲームへの接続指示に失敗";
    if(s==L"relay_reconnecting")return L"リレー再接続中";
    if(s==L"connection_failed_retry_relay")return L"接続失敗・次回リレー";
    if(s==L"connection_failed_retry")return L"接続失敗・再検索可能";
    if(s==L"desync_reported")return L"同期ズレを検出";
    if(s==L"game_interrupted")return L"対戦が中断されました";
    if(s==L"result_confirmation_timeout")return L"結果確認期限切れ";
    if(s==L"direct_quality"||s==L"direct_timeout"||s==L"direct_fallback"||s==L"peer_mapping_changed")return L"P2Pからリレーへ切替";
    if(s==L"relay_registration_lost")return L"リレー登録の復旧中";
    if(s==L"socket_error")return L"UDP通信エラー";
    if(s==L"rearm_timeout"||s==L"rearm_failed")return L"再戦準備に失敗";
    if(s==L"queue_expired")return L"検索期限切れ";
    return L"";
}
}
