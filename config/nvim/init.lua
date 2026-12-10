-- neovim config (requires 0.11+)
if vim.fn.has('nvim-0.11') == 0 then
  error('This configuration requires Neovim 0.11 or newer')
end

-- options
vim.g.mapleader = ' '
vim.g.maplocalleader = ' '

vim.opt.number = true
vim.opt.relativenumber = true
vim.opt.scrolloff = 8
vim.opt.wrap = false

vim.opt.tabstop = 2
vim.opt.shiftwidth = 2
vim.opt.expandtab = true
vim.opt.autoindent = true

vim.opt.ignorecase = true
vim.opt.smartcase = true
vim.opt.incsearch = true

vim.opt.undofile = true
vim.opt.splitright = true
vim.opt.splitbelow = true

if vim.fn.executable('xclip') == 1 or vim.fn.executable('wl-copy') == 1 then
  vim.opt.clipboard = 'unnamedplus'
end

-- keymaps
vim.keymap.set('n', '<leader>w', '<cmd>write<cr>', { desc = 'Save file' })
vim.keymap.set('n', '<leader>q', '<cmd>quit<cr>', { desc = 'Quit' })
vim.keymap.set('n', '<Esc>', '<cmd>nohlsearch<cr>', { desc = 'Clear search highlight' })

-- plugin manager (lazy.nvim)
local lazypath = vim.fn.stdpath('data') .. '/lazy/lazy.nvim'
if not (vim.uv or vim.loop).fs_stat(lazypath) then
  local result = vim.fn.system({
    'git', 'clone', '--filter=blob:none', '--branch=stable',
    'https://github.com/folke/lazy.nvim.git', lazypath,
  })
  if vim.v.shell_error ~= 0 then
    error('Failed to clone lazy.nvim: ' .. result)
  end
end
vim.opt.rtp:prepend(lazypath)

-- plugins
require('lazy').setup({
  -- colorscheme
  {
    'folke/tokyonight.nvim',
    priority = 1000,
    config = function()
      vim.cmd.colorscheme('tokyonight')
    end,
  },

  -- syntax (classic api on the master branch)
  {
    'nvim-treesitter/nvim-treesitter',
    branch = 'master',
    build = ':TSUpdate',
    config = function()
      require('nvim-treesitter.configs').setup({
        ensure_installed = { 'python', 'lua', 'bash', 'vim', 'vimdoc', 'verilog', 'vhdl' },
        highlight = { enable = true },
      })
    end,
  },

  -- completion
  {
    'hrsh7th/nvim-cmp',
    dependencies = { 'hrsh7th/cmp-nvim-lsp' },
    config = function()
      local cmp = require('cmp')
      cmp.setup({
        mapping = cmp.mapping.preset.insert({
          ['<CR>'] = cmp.mapping.confirm({ select = false }),
          ['<Tab>'] = cmp.mapping.select_next_item(),
          ['<S-Tab>'] = cmp.mapping.select_prev_item(),
        }),
        sources = { { name = 'nvim_lsp' } },
      })
    end,
  },

  -- lsp: servers come from packages.yaml; only installed ones are enabled
  {
    'neovim/nvim-lspconfig',
    dependencies = { 'hrsh7th/nvim-cmp', 'hrsh7th/cmp-nvim-lsp' },
    config = function()
      vim.lsp.config('*', { capabilities = require('cmp_nvim_lsp').default_capabilities() })
      local servers = {
        basedpyright = 'basedpyright-langserver',
        ruff = 'ruff',
        vhdl_ls = 'vhdl_ls',
        clangd = 'clangd',
      }
      for server, cmd in pairs(servers) do
        if vim.fn.executable(cmd) == 1 then
          vim.lsp.enable(server)
        end
      end
    end,
  },

  -- ctrl-hjkl moves between nvim splits and tmux panes
  { 'christoomey/vim-tmux-navigator' },

  -- fuzzy finder
  {
    'nvim-telescope/telescope.nvim',
    dependencies = { 'nvim-lua/plenary.nvim' },
    config = function()
      local builtin = require('telescope.builtin')
      vim.keymap.set('n', '<leader>ff', builtin.find_files, { desc = 'Find files' })
      vim.keymap.set('n', '<leader>fg', builtin.live_grep, { desc = 'Search text' })
    end,
  },
})
