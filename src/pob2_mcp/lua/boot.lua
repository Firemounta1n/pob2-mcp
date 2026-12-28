local requestJson = INPUT_JSON

arg = {}
package.path = "lua/?.lua;lua/?/init.lua;?.lua;" .. package.path
package.cpath = "./?.dll;" .. package.cpath
local function noop() end
for name in string.gmatch([[
RenderInit SetDrawColor GetDrawColor SetClearColor SetDrawLayer SetViewport
SetWindowTitle SetCursorPos DrawString DrawImage DrawImageQuad SetBlendMode
ConExecute ConClear ConPrintTable SetDPIScaleOverridePercent ShowCursor
IsKeyDown Paste Copy MakeDir RemoveDir SetWorkDir LaunchSubScript
AbortSubScript IsSubScriptRunning SpawnProcess OpenURL NewFileSearch
GetCloudProvider GetDrawLayer SetProfiling SetWindowIcon GetClipboardText ConPrintf
]], "%S+") do _G[name] = noop end
function GetTime() return math.floor(os.clock()*1000) end
function GetAsyncCount() return 0 end
DrawStringCursorIndex = GetAsyncCount
function GetCursorPos() return 0,0 end
function GetScreenSize() return 1600,900 end
GetVirtualScreenSize = GetScreenSize
function GetScreenScale() return 1 end
GetDPIScaleOverridePercent = GetScreenScale
DrawStringWidth = GetScreenScale
function GetScriptPath() return "" end
GetRuntimePath, GetUserPath, GetWorkDir = GetScriptPath, GetScriptPath, GetScriptPath
Deflate, Inflate = GetScriptPath, GetScriptPath
function NewImageHandle()
  return {Load=noop, ImageSize=function() return 1,1 end,
    IsValid=function() return true end, IsLoading=noop, Unload=noop, SetLoadingPriority=noop}
end
function StripEscapes(value) return (value:gsub("%^x%x%x%x%x%x%x",""):gsub("%^%d","")) end
function PCall(fn, ...)
  local result = {pcall(fn, ...)}
  if result[1] then return nil, unpack(result,2) end
  return result[2]
end
function LoadModule(name, ...) return assert(loadfile(name:gsub("%.lua$","")..".lua"))(...) end
function PLoadModule(name, ...) return PCall(LoadModule, name, ...) end
local callbacks = {}
function SetCallback(name, fn) callbacks[name] = fn end
function GetCallback(name) return callbacks[name] end
local app
function SetMainObject(value) app = value end
local originalRequire = require
function require(name)
  if name ~= "lcurl.safe" then return originalRequire(name) end
end
local openFile = io.open
io.open = function(name, mode)
  if (mode or "r"):match("[wa+]") or name:lower():match("settings.xml") then return nil end
  return openFile(name, mode)
end
os.execute, os.remove, os.rename = noop, noop, noop
dofile("Launch.lua")
app:OnInit()
local function frame()
  app:OnFrame()
  if app.promptMsg then error(app.promptMsg) end
end
frame()
local json = require("dkjson")
local request = assert(json.decode(requestJson))
