-- save by pressing Escape
vim.keymap.set('n', '<Esc>', ':w<CR>', { desc = 'Save' })
-- select all
vim.keymap.set('n', '<C-a>', 'ggVG', { desc = 'Select All' })
vim.keymap.set('i', '<C-M-b>', '<C-o>^', { desc = 'First Non-Whitespace Character' })
vim.keymap.set('i', '<C-M-d>', function()
  return vim.fn.getline('.'):find('%S') and '<C-o>^<C-o>"_D' or '<End>'
end, { expr = true, desc = 'Clear Line Text' })
vim.keymap.set({ 'n', 'i', 's' }, '<C-M-Left>', '<C-S-Left>', { desc = 'Select Previous Word' })
vim.keymap.set({ 'n', 'i', 's' }, '<C-M-Right>', '<C-S-Right>', { desc = 'Select Next Word' })
vim.keymap.set('s', '<BS>', '<Cmd>stopinsert<CR><C-g>"_c', { desc = 'Delete Selected Text' })
vim.keymap.set('s', '<Del>', '<Cmd>stopinsert<CR><C-g>"_c', { desc = 'Delete Selected Text' })
vim.keymap.set('s', '<CR>', '<Cmd>stopinsert<CR><C-g>"_c<CR>',
  { desc = 'Replace Selection With Newline' })
-- pasting over a selection no longer clobbers your clipboard
vim.cmd([[ xnoremap <expr> p 'pgv"'.v:register.'y' ]])

