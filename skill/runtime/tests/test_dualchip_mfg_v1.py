from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json

import pytest

import dualchip_mfg_v1 as m


ACCOUNT = dict(client='com.hypergryph.arknights', uid='123456789')


def depot_evt(taskid, data, done=True):
    return dict(msg=20003, details=dict(taskchain='Depot', taskid=taskid, what='DepotInfo',
                                       details=dict(done=done, data=json.dumps(data))))


def room(room_id='B301', product='赤金', quantity=99, *, used=0, seconds=7200, capacity=54):
    return dict(room_id=room_id, product=product, quantity=quantity, used=used,
                seconds=seconds, capacity=capacity, ready_control=bool(used), tab=1)


def test_exact_recipe_shortages_and_nonexecuting_options():
    rep = m.stock_report('Warrior', 4, {'3223': 2, '3222': 3, '32001': 0, '4006': 171})
    assert rep['deficit'] == 2
    assert [(r['id'], r['owned'], r['required'], r['deficit']) for r in rep['materials']] == [
        ('3222', 3, 4, 1), ('32001', 0, 2, 2)]
    assert [r['kind'] for r in rep['next_options']] == [
        'farm_class_chip_pack', 'redeem_catalyst', 'farm_vouchers_then_redeem']
    assert rep['next_options'][0]['stage'] == 'PR-D-2'
    assert rep['next_options'][1]['required'] == 180
    assert rep['next_options'][2]['deficit'] == 9
    assert all(r['authorized'] is False and r['executed'] is False for r in rep['next_options'])


def test_nonappearance_is_not_zero_and_current_promotion_quote_binds_target_only():
    rep = m.stock_report('Warrior', 3, {'32001': 8, '4006': 700}, quoted_owned=2)
    assert rep['deficit'] == 1
    assert rep['materials'][0]['owned'] is None and rep['materials'][0]['deficit'] is None
    assert rep['next_options'] == []
    assert m.stock_report('Warrior', 3, {})['deficit'] is None
    with pytest.raises(m.Hold, match='disagree'):
        m.stock_report('Warrior', 3, {'3223': 1}, quoted_owned=2)


def test_depot_requires_current_done_consistent_evidence():
    data = {'3223': 2, '3222': 4, '32001': 1}
    assert m.depot_counts([depot_evt(1, {'3223': 99}), depot_evt(2, {'3223': 10}, False),
                           depot_evt(2, data)], 2) == data
    with pytest.raises(m.Hold):
        m.depot_counts([depot_evt(2, data), depot_evt(2, {'3223': 3})], 2)
    with pytest.raises(m.Hold):
        m.depot_counts([depot_evt(2, {'3223': True})], 2)


def rows_real_layout():
    # Layout transcribed from original B301/B302 production_detail_0246.png;
    # deliberately include unrelated top bar, icon count and time values.
    return [('制造站B301', 735, 58), ('电力810/810', 1560, 54), ('设施列表', 175, 226),
            ('材料', 787, 224), ('产品', 1695, 229), ('中级作战记录', 1680, 381),
            ('99', 1352, 488), ('99', 1710, 541), ('生产份数', 1350, 590),
            ('总剩余时间', 1684, 610), ('140:49:36', 1680, 650),
            ('进驻人员 ATTENDANCE', 550, 861), ('仓库容量', 1712, 784),
            ('00/54', 1712, 831), ('收取', 1708, 964)]


def test_spatial_manufacturing_room_read_not_overview_or_icon_count():
    frame = dict(size=[1920, 1080], screenshot='frame.png', items=rows_real_layout())
    actual = m.room_from_frame(frame)
    assert (actual['room_id'], actual['product'], actual['quantity'], actual['used'],
            actual['capacity'], actual['seconds']) == ('B301', '中级作战记录', 99, 0, 54, 506976)
    assert m.room_from_frame(dict(frame, items=[r for r in frame['items'] if r[1] != 1352])) is None
    assert m.room_from_frame(dict(frame, items=[r for r in frame['items'] if r[0] != '设施列表'])) is None


def test_saved_v6_room_tab_level_pips_are_not_extra_room_digits():
    frame = dict(size=[1920, 1080], screenshot='frame.png', items=rows_real_layout()+[
        ('01000', 97, 317), ('02.0', 96, 442), ('03…', 96, 562)])
    assert m._Live.tabs(frame) == {1: (180, 317), 2: (180, 442), 3: (180, 562)}
    frame['items'].append(('04', 96, 540))
    assert m._Live.tabs(frame) == {}


def test_only_restorable_normal_line_and_enough_storage_eligible():
    rooms = [room('B401', '源石碎片'), room('B402', '近卫双芯片'),
             room('B301', '赤金', used=2, seconds=9300),
             room('B302', '中级作战记录', capacity=14),
             room('B303', '赤金', quantity=0),
             room('B304', '中级作战记录', seconds=0)]
    assert [s['room_id'] for s in m.candidates(rooms, 3)] == ['B304', 'B301']


class FakePort:
    """Substitute game I/O, not the service's transaction state machine."""
    def __init__(self, tmp):
        self.frame_path = tmp/'staff.png'
        self.frame_path.write_bytes(b'portrait_fixture')
        self.frame = dict(screenshot=str(self.frame_path), sha256=m._sha(self.frame_path))
        self.state = self.evidence(room())
        self.original = self.state.copy()
        self.actions = []
        self.stock = {'3223': 2, '3222': 7, '32001': 4}
        self.interrupt = None
        self.wrong_room = False
        self.bad_staff = False
        self.pending_modal = False
        self.binding = dict(pid=1234, mutex='test', device='test:5555', client=ACCOUNT['client'])

    def evidence(self, state):
        return dict(state, evidence=str(self.frame_path))

    def depot(self, account):
        assert account == ACCOUNT
        self.actions.append('depot')
        return self.stock.copy(), dict(path='some_depot.json')

    def enter_factory(self, _account):
        self.actions.append('enter_factory')
        return self.state.copy(), self.frame

    def rooms(self, *_args):
        return [self.state.copy(), self.evidence(room('B302', '源石碎片'))], self.frame

    def open_tab(self, _frame, _tab, expected):
        self.actions.append(('target_room', expected))
        if self.wrong_room:
            raise m.Hold('target physical room ID mismatch')
        return self.state.copy(), self.frame

    def staff_compare(self, *_args):
        return not self.bad_staff

    def preflight_commit(self, _original):
        pass

    def draft(self, original, _frame, key, product, qty, *, restoring=False):
        assert original['room_id'] == 'B301'
        self.actions.append(('draft', key, product, qty, restoring))
        self.prepared = (product, qty, restoring)
        return self.state.copy(), self.frame

    def apply_draft(self, _frame, room_id, after_intent):
        assert room_id == self.state['room_id'] == 'B301'
        product, qty, restoring = self.prepared
        after_intent(self.frame)
        self.actions.append(('apply', product, qty, restoring))
        if restoring:
            self.state = self.evidence(room(product=product, quantity=qty))
        else:
            self.state = self.evidence(room(product=product, quantity=0, used=5*qty, seconds=0))
            self.stock['3222'] -= 2*qty
            self.stock['32001'] -= qty
        if self.interrupt == product:
            self.interrupt = None
            raise m.Hold('process detached after effect')

    def stable_room(self, _tag):
        return self.state.copy(), self.frame

    def wait(self, _seconds):
        pass

    def shot(self, _tag):
        return self.frame

    def home(self, account):
        assert account == ACCOUNT

    def match(self, _frame, _key):
        return self.pending_modal

    def collect(self, room_before, _frame):
        self.actions.append(('collect', room_before['product']))
        if room_before['product'] == '近卫双芯片':
            self.stock['3223'] += self.state['used']//m.CHIP_VOLUME
        self.state['used'] = 0
        return self.state.copy(), self.frame


def run(tmp, port, run_id='run', **kw):
    app = SimpleNamespace(BASE=tmp, PKG=ACCOUNT['client'])
    with patch.object(m, '_Live', return_value=port):
        return m.service(app, tmp/run_id, expected_account=ACCOUNT, role='Warrior', required=3, **kw)


def test_full_transaction_one_borrow_exact_chip_while_restore_exact_quantity(tmp_path):
    port = FakePort(tmp_path)
    port.state['quantity'] = 57
    port.state['used'] = 4
    port.state['ready_control'] = True
    result = run(tmp_path, port)
    assert result['status'] == 'manufactured_verified'
    assert result['restored_room']['quantity'] == 57
    assert result['manufactured_quantity'] == 1
    assert not result['restoration_pending']
    assert port.actions == ['depot', 'enter_factory', ('target_room', 'B301'), ('collect', '赤金'),
        ('draft', 'ChooseDualchip-Warrior', '近卫双芯片', 1, False), ('apply', '近卫双芯片', 1, False),
        ('collect', '近卫双芯片'), ('draft', 'ChoosePureGold', '赤金', 57, True),
        ('apply', '赤金', 57, True), 'depot']
    assert json.loads(Path(result['journal']).read_text('utf-8'))['phase'] == 'complete'


def test_interrupt_after_chip_apply_new_out_reconciles_without_replay(tmp_path):
    port = FakePort(tmp_path)
    port.interrupt = '近卫双芯片'
    first = run(tmp_path, port, 'original')
    assert first['status'] == 'manufacturing_reconciliation_required' and first['restoration_pending']
    second = run(tmp_path, port, 'new_output', resume_only=True)
    assert second['status'] == 'manufactured_verified'
    assert second['journal'] == first['journal']
    assert port.actions.count(('apply', '近卫双芯片', 1, False)) == 1


def test_interrupt_after_restore_reads_original_without_resubmission(tmp_path):
    port = FakePort(tmp_path)
    port.interrupt = '赤金'
    first = run(tmp_path, port)
    assert first['phase'] == 'restore_final_intent'
    second = run(tmp_path, port, 'new', resume_only=True)
    assert second['status'] == 'manufactured_verified'
    assert port.actions.count(('apply', '赤金', 99, True)) == 1


def test_existing_modal_is_preserved_instead_of_navigating_or_confirming(tmp_path):
    port = FakePort(tmp_path)
    port.interrupt = '近卫双芯片'
    run(tmp_path, port)
    action_count = len(port.actions)
    port.pending_modal = True
    second = run(tmp_path, port, 'new', resume_only=True)
    assert second['status'] == 'manufacturing_reconciliation_required'
    assert len(port.actions) == action_count


def test_unknown_stocks_and_resume_without_transaction_do_not_reach_factory(tmp_path):
    port = FakePort(tmp_path)
    assert run(tmp_path, port, resume_only=True)['status'] == 'no_pending_manufacturing_transaction'
    assert not port.actions
    del port.stock['3222']
    result = run(tmp_path, port)
    assert result['status'] == 'inventory_counts_unverified'
    assert result['materials'][0]['owned'] is None
    assert port.actions == ['depot']


def test_wrong_room_blocks_before_preview(tmp_path):
    port = FakePort(tmp_path)
    port.wrong_room = True
    result = run(tmp_path, port)
    assert result['status'] == 'blocked_before_commit'
    assert not any(action[0] == 'draft' for action in port.actions)
