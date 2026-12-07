dofile('nvim/lua/vim_config.lua')
vim.opt.clipboard = ''
dofile('nvim/lua/keys.lua')
vim.opt.showmode = false
local mode_after_escape
vim.keymap.set({ 'n', 'i', 's' }, '<F12>', function()
  mode_after_escape = vim.fn.mode(1)
end)

local cases = {
  { 'move from end', '    alpha beta', 'A<C-M-b>X<Esc>', '    Xalpha beta' },
  { 'move from middle', '    alpha beta', '06li<C-M-b>X<Esc>', '    Xalpha beta' },
  { 'move from start', '    alpha beta', '0i<C-M-b>X<Esc>', '    Xalpha beta' },
  { 'move past tabs', '\t\talpha', 'A<C-M-b>X<Esc>', '\t\tXalpha' },
  { 'move on empty line', '', 'i<C-M-b>X<Esc>', 'X' },
  { 'clear from end', '    alpha beta', 'A<C-M-d>X<Esc>', '    X' },
  { 'clear from middle', '    alpha beta', '06li<C-M-d>X<Esc>', '    X' },
  { 'clear from start', '    alpha beta', '0i<C-M-d>X<Esc>', '    X' },
  { 'clear without indentation', 'alpha beta', 'A<C-M-d>X<Esc>', 'X' },
  { 'clear with tabs', '\t\talpha', 'A<C-M-d>X<Esc>', '\t\tX' },
  { 'clear with mixed indentation', ' \t alpha', 'A<C-M-d>X<Esc>', ' \t X' },
  { 'clear empty line', '', 'i<C-M-d>X<Esc>', 'X' },
  { 'clear spaces only', '    ', '0i<C-M-d>X<Esc>', '    X' },
  { 'clear tabs only', '\t\t', '0i<C-M-d>X<Esc>', '\t\tX' },
  { 'clear then paste', '    delete me', 'A<C-M-d><C-r>"<Esc>', '    copied value' },
  { 'clear unicode', '\t你好 world', 'A<C-M-d>X<Esc>', '\tX' },
  { 'select backward Backspace', 'one two three', 'A<C-M-Left><BS>X<Esc>', 'one two X' },
  { 'select forward Delete', 'one two three', '0i<C-M-Right><Del>X<Esc>', 'Xtwo three' },
  { 'select across tabs', 'one\t two', '0i<C-M-Right><BS>X<Esc>', 'Xtwo' },
  { 'select punctuation token', 'one.two tail', '0i<C-M-Right><BS>X<Esc>', 'Xtail' },
  { 'extend backward', 'one two three', 'A<C-M-Left><C-M-Left><Del>X<Esc>', 'one X' },
  { 'extend forward', 'one two three', '0i<C-M-Right><C-M-Right><BS>X<Esc>', 'Xthree' },
  { 'shrink forward selection', 'one two three',
    '0i<C-M-Right><C-M-Right><C-M-Left><BS>X<Esc>', 'Xtwo three' },
  { 'shrink backward selection', 'one two three',
    'A<C-M-Left><C-M-Left><C-M-Right><BS>X<Esc>', 'one two X' },
  { 'Normal select backward', 'one two three', '$<C-M-Left><BS>X<Esc>', 'one two Xe' },
  { 'Normal select forward', 'one two three', '0<C-M-Right><BS>X<Esc>', 'Xtwo three' },
  { 'selection Enter', 'one two three', '0i<C-M-Right><CR>X<Esc>',
    { '', 'Xtwo three', 'next line' } },
}

for _, case in ipairs(cases) do
  vim.cmd('enew!')
  vim.api.nvim_buf_set_lines(0, 0, -1, false, { case[2], 'next line' })
  vim.api.nvim_win_set_cursor(0, { 1, 0 })
  vim.fn.setreg('0', 'last yank')
  vim.fn.setreg('1', 'last line delete')
  vim.fn.setreg('-', 'last small delete')
  vim.fn.setreg('a', 'named register')
  vim.fn.setreg('"', 'copied value')
  local registers = {}
  for _, register in ipairs({ '"', '0', '1', '-', 'a' }) do
    registers[register] = vim.fn.getreg(register)
  end
  mode_after_escape = nil
  local keys = vim.api.nvim_replace_termcodes(case[3] .. '<F12>', true, false, true)
  vim.api.nvim_feedkeys(keys, 'xt', false)
  assert(mode_after_escape == 'n', case[1] .. ': Escape returns to Normal mode')
  local expected = type(case[4]) == 'table' and case[4] or { case[4], 'next line' }
  local actual = vim.api.nvim_buf_get_lines(0, 0, -1, false)
  assert(vim.deep_equal(actual, expected), case[1] .. ': ' .. vim.inspect(actual))
  for register, value in pairs(registers) do
    assert(vim.fn.getreg(register) == value, case[1] .. ': preserved register ' .. register)
  end
  assert(actual[#actual] == 'next line', case[1] .. ': next line')
end

assert(vim.fn.maparg('<M-b>', 'i') == '', 'Released Option+b')
assert(vim.fn.maparg('<M-d>', 'i') == '', 'Released Option+d')
assert(vim.fn.maparg('<C-b>', 'i') == '', 'Released Insert-mode Ctrl+b')
assert(vim.fn.maparg('<C-d>', 'i') == '', 'Released Insert-mode Ctrl+d')
assert(vim.fn.maparg('<C-b>', 'n') == '', 'Normal-mode Ctrl+b')
assert(vim.fn.maparg('<C-d>', 'n') == '', 'Normal-mode Ctrl+d')
assert(vim.fn.maparg('<Esc>', 'n') == ':w<CR>', 'Existing save mapping')
assert(vim.fn.maparg('<C-a>', 'n') == 'ggVG', 'Existing select-all mapping')
print(('PASS: %d editing cases, preserved registers, and released Ctrl mappings'):format(#cases))
