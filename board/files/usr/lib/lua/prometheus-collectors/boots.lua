-- How the boot before each start ended, counted from /root/crash/boots.log (written by /etc/init.d/stable)
local function scrape()
  local n = { clean = 0, panic = 0, hang = 0, power = 0 }
  local f = io.open("/root/crash/boots.log")
  if f then
    for line in f:lines() do
      local k = line:match("previous=(%a+)")
      if k and n[k] then n[k] = n[k] + 1 end
    end
    f:close()
  end
  local m = metric("node_boots_total", "counter")
  for k, v in pairs(n) do m({ previous = k }, v) end
end

return { scrape = scrape }
