"""SpoolLink world: multiACE reports the card UID of the slot feeding each
ACE head to filament_detect (paxx Filament Manager + SpoolLink card
resolve), and sends card_uid with a resolver spool_id only when the binding
was made by that UID. Real SpoolMixin methods on a stub, a fake
filament_detect and a recording webhooks object."""
import importlib
import os
import sys
import types

UID = '1D08A8DC990000'
UID_BYTES = [0x1D, 0x08, 0xA8, 0xDC, 0x99, 0x00, 0x00]
UID2 = '04A1B2C3D4E5F6'


class H:
    EXTRAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..',
                          'multiace', 'klipper', 'extras')
    PKG = 'multiace_spoollink_uid_extras'

    @staticmethod
    def load_ace():
        name = H.PKG + '.ace'
        if name in sys.modules:
            return sys.modules[name]
        pkg = types.ModuleType(H.PKG)
        pkg.__path__ = [H.EXTRAS]
        sys.modules[H.PKG] = pkg
        return importlib.import_module(name)


def _struct(event_time=True):
    s = {'VENDOR': 'NONE', 'MAIN_TYPE': 'NONE', 'SUB_TYPE': 'NONE',
         'ALPHA': 255, 'COLOR_NUMS': 1, 'ARGB_COLOR': 0xFFFFFFFF,
         'RGB_1': 0xFFFFFF, 'OFFICIAL': False, 'CARD_UID': 0,
         'CARD_TYPE': ''}
    if event_time:
        s['CARD_EVENT_TIME'] = 0
    return s


def _install_fp(event_time=True):
    """The firmware's `extras.filament_protocol` (imported lazily)."""
    extras = sys.modules.get('extras') or types.ModuleType('extras')
    fp = types.ModuleType('extras.filament_protocol')
    fp.FILAMENT_INFO_STRUCT = _struct(event_time)
    extras.filament_protocol = fp
    sys.modules['extras'] = extras
    sys.modules['extras.filament_protocol'] = fp


class FakeFD(object):
    def __init__(self):
        self._filament_info = [_struct() for _ in range(4)]


class FakeWebhooks(object):
    def __init__(self):
        self.calls = []

    def call_remote_method(self, method, **kw):
        self.calls.append((method, kw))


class FakeReactor(object):
    def __init__(self):
        self.t = 100.0

    def monotonic(self):
        self.t += 1.0
        return self.t


_NAMES = ('_spoollink_uid_tick', '_spoollink_uid_retreat',
          '_spoollink_uid_forget_all',
          '_spoollink_uid_log', '_spoollink_head_slot_uid',
          '_spoollink_bound_uid', '_spoollink_fd_capable',
          '_fd_card_uid_hex', '_spoollink_tag_data',
          '_fd_write', '_spoollink_send',
          '_spoollink_active', '_slot_read_uid', '_sku_canon', '_sku_codes',
          '_spool_key')


def _rig(mode='spoollink', event_time=True, fd=True):
    H.load_ace()
    SP = sys.modules[H.PKG + '.ace_spool']
    _install_fp(event_time)

    class Printer(object):
        def __init__(self):
            self.fd = FakeFD() if fd else None
            self.wh = FakeWebhooks()

        def lookup_object(self, name, default=None):
            return {'filament_detect': self.fd,
                    'webhooks': self.wh}.get(name, default)

    class Ace(object):
        locals().update({n: SP.SpoolMixin.__dict__[n] for n in _NAMES})

        def __init__(self):
            self.spool_mode = mode
            self.printer = Printer()
            self.reactor = FakeReactor()
            self._swap_in_progress = False
            self._loading_heads = set()
            self._head_source = {0: None, 1: None, 2: None, 3: None}
            self._rc_last_uid = {}
            self._info_per_ace = {0: {'slots': [{} for _ in range(4)]}}
            self._raw_sku = {}
            self._spools = {}
            self._spool_binding = {}
            self._spoollink_sent = {}
            self._spoollink_uid_reported = {}
            self.ace_heads = {0, 1, 2, 3}

        def head_uses_ace(self, head):
            return head in self.ace_heads

        def _raw(self, i):
            return i

        def _disp(self, i):
            return i + 1

        def _slot_read_sku_raw(self, a, s):
            return self._raw_sku.get((a, s), '')

        def _ptc_spool_id_for(self, head):
            return 0

        # test helpers
        def load(self, head, a, s, uid, typ='PLA', color='F3E500',
                 brand='', subtype='', fmt='anycubic', sku='AHPLVY-106'):
            self._head_source[head] = {'ace_index': a, 'slot': s,
                                       'type': typ, 'subtype': subtype,
                                       'color': color, 'brand': brand}
            if uid:
                self._rc_last_uid[(a, s)] = uid
            self._info_per_ace[a]['slots'][s] = {'tag_format': fmt}
            self._raw_sku[(a, s)] = sku

        def fd_entry(self, head):
            return self.printer.fd._filament_info[head]

    return Ace()


# -- report on load ---------------------------------------------------------

def test_load_reports_uid_and_tag_data_not_official():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    e = ace.fd_entry(0)
    assert e['CARD_UID'] == UID_BYTES
    assert e['OFFICIAL'] is False
    assert e['CARD_EVENT_TIME'] > 0
    assert e['MAIN_TYPE'] == 'PLA'
    assert e['RGB_1'] == 0xF3E500
    assert e['ARGB_COLOR'] == (0xFF << 24) | 0xF3E500
    # brand empty -> no vendor (see test_anycubic_layout_without_brand_...)
    assert e['VENDOR'] == 'NONE'
    assert e['SUB_TYPE'] == 'NONE'      # no subtype -> left at the default
    # other channels untouched
    assert ace.fd_entry(1)['CARD_UID'] == 0


def test_repeat_tick_does_not_rewrite():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    t = ace.fd_entry(0)['CARD_EVENT_TIME']
    for _ in range(5):
        ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_EVENT_TIME'] == t


def test_same_uid_already_present_is_adopted_without_new_event():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace.fd_entry(0)['CARD_UID'] = list(UID_BYTES)
    ace.fd_entry(0)['CARD_EVENT_TIME'] = 7.0
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_EVENT_TIME'] == 7.0
    assert ace._spoollink_uid_reported[0]['uid'] == UID


def test_edit_after_load_is_refreshed_without_new_event():
    """E17: the user corrects the colour of a loaded head (slot override /
    display edit, folded into head_source). The entry follows with the
    SAME event time, so SpoolLink does not resolve twice."""
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    t = ace.fd_entry(0)['CARD_EVENT_TIME']
    assert ace.fd_entry(0)['RGB_1'] == 0xF3E500
    ace._head_source[0].update({'color': 'F5A0C8', 'brand': 'eSUN'})
    ace._spoollink_uid_tick()
    e = ace.fd_entry(0)
    assert e['RGB_1'] == 0xF5A0C8 and e['VENDOR'] == 'eSUN'
    assert e['CARD_EVENT_TIME'] == t
    assert e['CARD_UID'] == UID_BYTES
    ace._spoollink_uid_tick()                   # stable: no further write
    assert ace.fd_entry(0)['CARD_EVENT_TIME'] == t


def test_override_wins_over_raw_tag_capture():
    """E23: a tag that turns readable again rewrites head_source with the
    raw tag data and drops the slot override; the display push still
    applies it. The report applies it too (on a copy), so the Manager
    shows no MISMATCH - and head_source itself stays untouched."""
    ace = _rig()
    AM = sys.modules[H.PKG + '.ace']
    ace._overlay_override = types.MethodType(
        AM.MultiAce.__dict__['_overlay_override'], ace)
    ov = {}
    ace._override_for = lambda a, s: ov.get((a, s))
    ace.load(0, 0, 0, UID, typ='PETG', color='FFFFFF')
    ov[(0, 0)] = {'material': 'PETG', 'subtype': 'Basic',
                  'brand': 'Generic', 'color': '#ff0000'}
    ace._spoollink_uid_tick()
    e = ace.fd_entry(0)
    assert e['RGB_1'] == 0xFF0000 and e['SUB_TYPE'] == 'Basic'
    assert 'VENDOR' not in e or e['VENDOR'] == 'NONE'    # generic left out
    assert ace._head_source[0]['color'] == 'FFFFFF'      # copy only
    t = e['CARD_EVENT_TIME']
    del ov[(0, 0)]                      # override gone: capture again
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['RGB_1'] == 0xFFFFFF
    assert ace.fd_entry(0)['CARD_EVENT_TIME'] == t


def test_data_refresh_skipped_after_external_clear():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    ace.printer.fd._filament_info[0] = _struct()          # e.g. unassign
    ace._head_source[0].update({'color': 'F5A0C8'})
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0


# -- swap / unload / restart -----------------------------------------------

def test_swap_to_other_slot_reports_new_uid():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    t = ace.fd_entry(0)['CARD_EVENT_TIME']
    ace.load(0, 0, 1, UID2, fmt='openspool', sku='', color='112233')
    ace._spoollink_uid_tick()
    e = ace.fd_entry(0)
    assert e['CARD_UID'] == list(bytes.fromhex(UID2))
    assert e['CARD_EVENT_TIME'] > t
    assert e['RGB_1'] == 0x112233
    assert 'VENDOR' not in e or e['VENDOR'] == 'NONE'


def test_unload_clears_our_entry():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    ace._head_source[0] = None
    ace._spoollink_uid_tick()
    e = ace.fd_entry(0)
    assert e['CARD_UID'] == 0
    assert e['MAIN_TYPE'] == 'NONE'
    assert e['OFFICIAL'] is False
    assert 0 not in ace._spoollink_uid_reported


def test_unload_leaves_foreign_entry_alone():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    ace.fd_entry(0)['CARD_UID'] = list(bytes.fromhex(UID2))   # someone else
    ace._head_source[0] = None
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == list(bytes.fromhex(UID2))


def test_external_clear_is_not_undone():
    """An unload clear or a hand unassign empties the entry while the head
    still has its source: re-writing would re-fire SpoolLink's resolve and
    re-claim a spool that was just released."""
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    ace.printer.fd._filament_info[0] = _struct()
    for _ in range(3):
        ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0


def test_restart_reports_again():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    # Klipper restart: filament_detect empty, RAM memory gone
    ace.printer.fd._filament_info[0] = _struct()
    ace._spoollink_uid_reported = {}
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES


def test_mode_round_trip_retreats_and_reports_again():
    """Leaving spoollink (cmd_ACE_SET_SPOOLMAN calls forget_all): our
    entries are cleared (the exit-clear only reaches heads with a spool id),
    the memory is dropped, a foreign entry stays. Coming back reports every
    loaded head again."""
    ace = _rig()
    ace.load(0, 0, 0, UID)                       # unknown card
    ace.load(1, 0, 1, UID2, fmt='openspool', sku='', color='112233')
    ace.load(2, 0, 2, UID)
    ace._spoollink_uid_tick()
    ace.printer.fd._filament_info[1] = _struct()                 # exit-clear
    ace.fd_entry(2)['CARD_UID'] = list(bytes.fromhex(UID2))      # foreign
    ace.spool_mode = 'spoolman'
    ace._spoollink_uid_forget_all()     # the mode switch's exit hook
    ace._spoollink_uid_tick()           # no reports in the other world
    assert ace.fd_entry(0)['CARD_UID'] == 0
    assert ace.fd_entry(0)['OFFICIAL'] is False
    assert ace.fd_entry(2)['CARD_UID'] == list(bytes.fromhex(UID2))
    assert ace._spoollink_uid_reported == {}
    ace.spool_mode = 'spoollink'
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES
    assert ace.fd_entry(1)['CARD_UID'] == list(bytes.fromhex(UID2))



class _GCmd(object):
    def __init__(self, **params):
        self.params = params

    def get(self, name, default=None):
        return self.params.get(name, default)

    def get_int(self, name, default=None, minval=None, maxval=None):
        v = self.params.get(name)
        return default if v is None else int(v)


def test_mode_switch_command_runs_the_exit_hook():
    """CR14: the real ACE_SET_SPOOLMAN wiring, not the hook alone - leaving
    spoollink clears our entry, coming back reports it again. Fails if the
    forget_all call leaves the exit branch."""
    ace = _rig()
    ST = sys.modules[H.PKG + '.ace_settings']
    cmd = types.MethodType(
        ST.SettingsMixin.__dict__['cmd_ACE_SET_SPOOLMAN'], ace)
    ace.spoolman_url = 'http://spoolman.invalid:7912'
    ace.spoolman_auto = False
    ace._spoollink_agent_present = lambda: True
    ace._ptc_official_for = lambda h: False
    ace._spoollink_smid_for = lambda h: 0
    ace._wt_persist = lambda *a, **k: ''
    ace.log_always = lambda msg: None
    ace.load(0, 0, 0, UID)                       # unknown card
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES
    cmd(_GCmd(MODE='spoolman', PERSIST='0'))
    assert ace.spool_mode == 'spoolman'
    assert ace.fd_entry(0)['CARD_UID'] == 0
    assert ace._spoollink_uid_reported == {}
    cmd(_GCmd(MODE='spoollink', PERSIST='0'))
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES



def test_failed_retreat_is_logged(caplog):
    """CR15: a retreat that raises must leave a log line, not vanish."""
    import logging
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()

    def boom(head):
        raise RuntimeError('shape changed')
    ace._fd_card_uid_hex = boom
    with caplog.at_level(logging.INFO):
        ace._spoollink_uid_forget_all()
    assert 'head 0: UID retreat failed: shape changed' in caplog.text


# -- gates -----------------------------------------------------------------

def test_no_report_outside_spoollink_world():
    for mode in ('local', 'spoolman'):
        ace = _rig(mode=mode)
        ace.load(0, 0, 0, UID)
        ace._spoollink_uid_tick()
        assert ace.fd_entry(0)['CARD_UID'] == 0


def test_no_report_without_event_time_field():
    ace = _rig(event_time=False)
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0


def test_no_filament_detect_is_quiet():
    ace = _rig(fd=False)
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()     # must not raise
    assert ace._spoollink_uid_reported == {}


def test_no_uid_no_report():
    ace = _rig()
    ace.load(0, 0, 0, '')
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0


def test_truncated_cascade_uid_not_reported():
    ace = _rig()
    ace.load(0, 0, 0, '88043EA5')
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0


def test_full_4_byte_uid_is_reported():
    ace = _rig()
    ace.load(0, 0, 0, 'A1B2C3D4', fmt='mifare', sku='')
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == [0xA1, 0xB2, 0xC3, 0xD4]


def test_non_ace_head_not_reported():
    ace = _rig()
    ace.ace_heads = {1, 2, 3}
    ace.load(0, 0, 0, UID)
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0


def test_swap_in_progress_defers():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._swap_in_progress = True
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0
    ace._swap_in_progress = False
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES


def test_head_still_loading_defers():
    # ACE_LOAD_HEAD stamps head_source before the feed; the UID must wait
    # for the load to finish, as the heal loop does.
    ace = _rig()
    ace.load(0, 0, 0, UID)
    ace._loading_heads.add(0)
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == 0
    ace._loading_heads.discard(0)
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES


def test_failed_load_is_not_reported_and_clears_our_entry():
    for flag in ('load_failed', 'gate_empty'):
        ace = _rig()
        ace.load(0, 0, 0, UID)
        ace._head_source[0][flag] = True
        ace._spoollink_uid_tick()
        assert ace.fd_entry(0)['CARD_UID'] == 0, flag
        ace._head_source[0][flag] = False
        ace._spoollink_uid_tick()
        assert ace.fd_entry(0)['CARD_UID'] == UID_BYTES, flag
        ace._head_source[0][flag] = True
        ace._spoollink_uid_tick()
        assert ace.fd_entry(0)['CARD_UID'] == 0, flag
        assert 0 not in ace._spoollink_uid_reported, flag


# -- vendor ----------------------------------------------------------------

def test_vendor_from_brand():
    ace = _rig()
    ace.load(0, 0, 0, UID, brand='Polymaker', fmt='openspool', sku='')
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['VENDOR'] == 'Polymaker'


def test_generic_brand_not_reported():
    ace = _rig()
    ace.load(0, 0, 0, UID, brand='Generic', fmt='openspool', sku='')
    ace._spoollink_uid_tick()
    assert ace.fd_entry(0)['VENDOR'] == 'NONE'


def test_anycubic_layout_without_brand_reports_no_vendor():
    """The Anycubic layout has no signature and is written to third-party
    spools too, so a factory-looking article code does not make the spool
    an Anycubic one. Without a brand no VENDOR goes out - which also keeps
    the Filament Manager from flagging MISMATCH against the 'Generic'
    multiACE stores in print_task_config for an empty brand."""
    for code in ('AHPLVY-106', 'PETG-BLK', UID, 'SM12', '42'):
        ace = _rig()
        ace.load(0, 0, 0, UID, sku=code)
        ace._spoollink_uid_tick()
        assert ace.fd_entry(0)['VENDOR'] == 'NONE', code


# -- card_uid on the resolver call -----------------------------------------

def _bind(ace, sku, smid='4'):
    ace._spools['1'] = {'id': '1', 'spoolman_id': smid, 'sku': sku}
    ace._spool_binding[ace._spool_key(0, 0)] = '1'


def test_resolver_carries_card_uid_for_uid_binding():
    ace = _rig()
    ace.load(0, 0, 0, UID)
    _bind(ace, '%s,AHPLVY-106' % UID)
    assert ace._spoollink_send(0, 4, 'push') is True
    method, kw = ace.printer.wh.calls[-1]
    assert method == 'spoollink_resolve_spool'
    assert kw == {'channel': 0, 'spool_id': 4, 'card_uid': UID}


def test_resolver_without_card_uid_for_sku_only_binding():
    """Second roll of one article, bound by the shared SKU: its UID must not
    be linked to the first roll's spool."""
    ace = _rig()
    ace.load(0, 0, 0, UID2)
    _bind(ace, '%s,AHPLVY-106' % UID)
    ace._spoollink_send(0, 4, 'push')
    assert ace.printer.wh.calls[-1][1] == {'channel': 0, 'spool_id': 4}


def test_resolver_without_card_uid_on_old_firmware():
    ace = _rig(event_time=False)
    ace.load(0, 0, 0, UID)
    _bind(ace, UID)
    ace._spoollink_send(0, 4, 'push')
    assert ace.printer.wh.calls[-1][1] == {'channel': 0, 'spool_id': 4}


def test_resolver_without_card_uid_for_truncated_uid():
    ace = _rig()
    ace.load(0, 0, 0, '88043EA5')
    _bind(ace, '88043EA5')
    ace._spoollink_send(0, 4, 'push')
    assert ace.printer.wh.calls[-1][1] == {'channel': 0, 'spool_id': 4}


def test_last_resend_drops_card_uid():
    """E14: SpoolLink drops the whole resolve when the card_uid cannot be
    used (native tag store on an old Spoolman, card on several spools).
    The last of the SPOOLLINK_SEND_MAX sends goes without it, so the spool
    id still lands."""
    ace = _rig()
    ace.load(0, 0, 0, UID)
    _bind(ace, UID)
    SP = sys.modules[H.PKG + '.ace_spool']
    sent = []
    for _ in range(SP.SPOOLLINK_SEND_MAX):
        ace._spoollink_send(0, 4, 'verify')
        sent.append(ace.printer.wh.calls[-1][1].get('card_uid'))
    assert sent == [UID] * (SP.SPOOLLINK_SEND_MAX - 1) + [None]
    # a new spool starts with the card again
    ace._spoollink_sent[0] = {'sid': 5, 'n': 0, 't': 0.}
    ace._spoollink_send(0, 5, 'push')
    assert ace.printer.wh.calls[-1][1].get('card_uid') == UID


def test_send_for_another_spool_starts_its_own_budget():
    """CR13: an exhausted count of an earlier spool must not carry over -
    the first send for a new spool keeps the card and starts at attempt 1
    (the 'assign' path does not reset the entry itself)."""
    ace = _rig()
    ace.load(0, 0, 0, UID)
    _bind(ace, UID)
    SP = sys.modules[H.PKG + '.ace_spool']
    ace._spoollink_sent[0] = {'sid': 4, 'n': SP.SPOOLLINK_SEND_MAX + 1,
                              't': 0.}
    ace._spoollink_send(0, 5, 'assign')
    assert ace.printer.wh.calls[-1][1].get('card_uid') == UID
    assert ace._spoollink_sent[0]['sid'] == 5
    assert ace._spoollink_sent[0]['n'] == 1
