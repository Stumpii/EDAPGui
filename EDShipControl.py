from __future__ import annotations

from typing import TypedDict

import numpy as np
from libpasteurize.fixes import fix_add_future_standard_library_import

from EDAP_data import *
from RPYLineEditor import convert_curve_to_float, convert_curve_to_str, closest_angle, moving_average
from Screen import set_focus_elite_window
from StatusParser import StatusParser
from time import sleep


def scale(inp: float, in_min: float, in_max: float, out_min: float, out_max: float, clamp: bool) -> float:
    """ Does scaling of the input based on input and output min/max.
    @param inp: The input, typically with the range in_min to in_max, but can extend outside.
    @param in_min: The min input value.
    @param in_max: The max input value.
    @param out_min: The min output value.
    @param out_max: The max output value.
    @param clamp: Clamp the output to out_min and out_max.
    @return: The calculated input interpolated or extrapolated by the given ranges.
    """
    x = (inp - in_min) / (in_max - in_min) * (out_max - out_min) + out_min
    if clamp:
        return max(min(x, out_max), out_min)
    else:
        return x


class TargetOffset(TypedDict):
    """
    Dictionary containing target information.
    """
    roll: float # Roll in deg (ccw -180.0 to cw 180.0, 0.0 at the top)
    pit: float # Y in deg (-180.0 to 180.0, 0.0 in the center)
    yaw: float # X in deg (-180.0 to 180.0, 0.0 in the center)
    radius: float # Distance to pitch-yaw point
    occ: bool # Occluded (when True)
    conf: float # Match confidence (0.0 - 1.0)
    image: np.ndarray

class CompassOffset(TypedDict):
    """
    Dictionary containing navigation (compass) information.
    """
    x: float # X as percent (-1.0 to 1.0, 0.0 in the center)
    y: float # X as percent (-1.0 to 1.0, 0.0 in the center)
    z: float # -1.0 if nav point behind, 1.0 if nav point ahead
    roll: float # Roll in deg (ccw -180.0 to cw 180.0, 0.0 at the top)
    pit: float # Y in deg (-180.0 to 180.0, 0.0 in the center)
    yaw: float # X in deg (-180.0 to 180.0, 0.0 in the center)
    pit_raw: float # Y in deg (-90.0 to 90.0, 0.0 in the center, even when nav point behind)
    yaw_raw: float # X in deg (-90.0 to 90.0, 0.0 in the center, even when nav point behind)
    radius: float # Distance to pitch-yaw point
    conf: float # Match confidence (0.0 - 1.0)
    image: np.ndarray
    bad_roll: bool # Cannot determine Roll value
    bad_pit: bool # Cannot determine Pitch value
    bad_yaw: bool # Cannot determine Yaw value


class CompassTargetOffset(TypedDict):
    """
    Dictionary containing navigation (compass) and/or Target information.
    """
    roll: float # Roll in deg (ccw -180.0 to cw 180.0, 0.0 at the top)
    pit: float # Y in deg (-180.0 to 180.0, 0.0 in the center)
    yaw: float # X in deg (-180.0 to 180.0, 0.0 in the center)
    pit_raw: float # Y in deg (-90.0 to 90.0, 0.0 in the center, even when nav point behind)
    yaw_raw: float # X in deg (-90.0 to 90.0, 0.0 in the center, even when nav point behind)
    radius: float # Distance to pitch-yaw point
    tar_occ: bool # Occluded (when True)
    tar_behind: bool # Target is behind
    used_compass: bool # Used compass offset data
    used_target: bool # Used target offset data
    bad_roll: bool # Cannot determine Roll value
    bad_pit: bool # Cannot determine Pitch value
    bad_yaw: bool # Cannot determine Yaw value
    compass_offset: CompassOffset | None
    target_offset: TargetOffset | None

class ThrottleDemand(TypedDict):
    """
    Dictionary containing target information.
    """
    RollRate: dict[str, float]
    PitchRate: dict[str, float]
    YawRate: dict[str, float]


class ThrottleDemandArrays(TypedDict):
    """
    Dictionary containing target information.
    """
    Roll_Xs: list[float]
    Roll_Ys: list[float]
    Pitch_Xs: list[float]
    Pitch_Ys: list[float]
    Yaw_Xs: list[float]
    Yaw_Ys: list[float]


class EDShipControl:
    """ Handles ship control, FSD, SC, etc. """

    def __init__(self, ed_ap, screen, keys, cb):
        self.ap = ed_ap
        self.ocr = ed_ap.ocr
        self.screen = screen
        self.keys = keys
        self.ap_ckb = cb
        self.status_parser = StatusParser()

    def add_to_roll_curve(self, angle: float, rate: float):
        """
        Add a point to the current curve of the current ship.
        @param angle: The angle to add in degrees.
        @param rate: The rate of movement to move that angle in deg/seconds.
        @return: N/A
        """
        # Reject input if the angle > 180 deg or the rate is > 200 deg/sec.
        if abs(angle) > 180 or rate > 200:
            return

        throttle = self.get_throttle_demand_dict()
        if throttle:
            c = convert_curve_to_float(throttle['RollRate'])
            if c:
                # Add the new item. Conversion will sort them.
                a = closest_angle(abs(angle))
                # Don't want to add a zero angle
                if a > 0.01:
                    c[a] = round(rate, 2)
                    # Convert back to str which will sort the values automatically.
                    s = convert_curve_to_str(c)
                    if s:
                        throttle['RollRate'] = s

                        self.ap_ckb('log', f'Added a point to the {self.ap.speed_demand} '
                                           f'Roll curve at {a} deg, {round(rate, 2)} deg/s.')

    def add_to_pitch_curve(self, angle: float, rate: float):
        """
        Add a point to the current curve.
        @param angle: The angle to add in degrees.
        @param rate: The rate of movement to move that angle in deg/seconds.
        @return: N/A
        """
        # Reject input if the angle > 180 deg or the rate is > 200 deg/sec.
        if abs(angle) > 180 or rate > 200:
            return

        throttle = self.get_throttle_demand_dict()
        if throttle:
            c = convert_curve_to_float(throttle['PitchRate'])
            if c:
                # Add the new item. Conversion will sort them.
                a = closest_angle(abs(angle))
                # Don't want to add a zero angle
                if a > 0.01:
                    c[a] = round(rate, 2)
                    # Convert back to str which will sort the values automatically.
                    s = convert_curve_to_str(c)
                    if s:
                        throttle['PitchRate'] = s

                        self.ap_ckb('log', f'Added a point to the {self.ap.speed_demand} '
                                           f'Pitch curve at {a} deg, {round(rate, 2)} deg/s.')

    def add_to_yaw_curve(self, angle: float, rate: float):
        """
        Add a point to the current curve.
        @param angle: The angle to add in degrees.
        @param rate: The rate of movement to move that angle in deg/seconds.
        @return: N/A
        """
        # Reject input if the angle > 180 deg or the rate is > 200 deg/sec.
        if abs(angle) > 180 or rate > 200:
            return

        throttle = self.get_throttle_demand_dict()
        if throttle:
            c = convert_curve_to_float(throttle['YawRate'])
            if c:
                # Add the new item. Conversion will sort them.
                a = closest_angle(abs(angle))
                # Don't want to add a zero angle
                if a > 0.01:
                    c[a] = round(rate, 2)
                    # Convert back to str which will sort the values automatically.
                    s = convert_curve_to_str(c)
                    if s:
                        throttle['YawRate'] = s
                        self.ap_ckb('log', f'Added a point to the {self.ap.speed_demand} '
                                           f'Yaw curve at {a} deg, {round(rate, 2)} deg/s.')

    def get_throttle_demand_dict(self) -> ThrottleDemand | None:
        """
        Gets the current RPY tuning curve for the current ship. Or None if neither are valid.
        @return: The ThrottleDemand dict containing the RPY curves:
            {   'RollRate': dict[str, float],
                'PitchRate': dict[str, float],
                'YawRate': dict[str, float] }
        """
        # Check if a ship config loaded
        if self.ap.current_ship_cfg:
            # Check the throttle demand is in the ship config
            if self.ap.speed_demand in self.ap.current_ship_cfg:
                # Select the throttle demand
                throttle_demand = self.ap.current_ship_cfg[self.ap.speed_demand]
                return throttle_demand

        return None


    def goto_cockpit_view(self) -> bool:
        """ Goto cockpit view.
        @return: True once complete.
        """
        if self.status_parser.get_gui_focus() == GuiFocusNoFocus:
            return True

        # Go down to cockpit view
        while not self.status_parser.get_gui_focus() == GuiFocusNoFocus:
            self.keys.send("UI_Back")  # make sure back in cockpit view

        return True


    def roll_clockwise_anticlockwise(self, deg: float, auto_tune: bool = False, cur_deg: float = 0.0, cur_offset: CompassTargetOffset | None = None) -> CompassTargetOffset | None:
        """ Roll in deg. (> 0.0 for roll right, < 0.0 for roll left)
        @param deg: The angle to turn in degrees
        @param auto_tune: Enable auto-tuning of ship
        @param cur_deg: Our current angle used for tuning
        @return: N/A.
        """
        close = 1.0
        abs_deg = abs(deg)
        htime = abs_deg / self.ap.rollrate

        if self.ap.speed_demand is None:
            self.ap.set_throttle_75()

        # Get the rate for the current angle
        rate = self.get_roll_rate(deg)
        if rate:
            htime = abs_deg / rate

        # Check if we are rolling right or left and perform the movement.
        if deg > 0.0:
            self.keys.send('RollRightButton', hold=htime)
        else:
            self.keys.send('RollLeftButton', hold=htime)

        # Calculate error
        # Calc the position we want to achieve
        sp = cur_deg - deg
        # Wait for ship to stabilize. Calc the delay from the angle 0 - 45 deg = 0.1 - 0.75 Sec. 45 deg is where the
        # rate no longer increases.
        dly = scale(abs_deg, 0.0, 45.0, 0.275, 0.75, True)
        sleep(dly)

        # Take current reading
        off = self.ap.get_compass_target_offset()
        if off and cur_offset:
            if auto_tune:
                # Only autotune if the previous and current offsets used both compass or both target, but not a mix.
                found = False
                tar_deg = 0.0
                cur_tar_deg = 0.0
                act_ang = 0.0
                act_rate = 0.0
                if off['target_offset']['conf'] > 0.0 and cur_offset['target_offset']['conf'] > 0.0:
                    tar_deg = off['target_offset']['roll']
                    cur_tar_deg = cur_offset['target_offset']['roll']

                    # Add angle and time to curve
                    act_ang = abs(cur_tar_deg - tar_deg)
                    act_rate = act_ang / htime

                    found=True
                    self.ap_ckb('log', f'roll_clockwise_anticlockwise: Target-Target tuning.')

                elif off['compass_offset']['conf'] > 0.0 and cur_offset['compass_offset']['conf'] > 0.0:
                    tar_deg = off['compass_offset']['roll']
                    cur_tar_deg = cur_offset['compass_offset']['roll']

                    # Add angle and time to curve
                    act_ang = abs(cur_tar_deg - tar_deg)
                    act_rate = act_ang / htime

                    # Don't include compass detection for small angles
                    if act_ang > 30.0:
                        found = True
                        self.ap_ckb('log', f'roll_clockwise_anticlockwise: Compass-Compass tuning.')

                if found:
                    # Add a new point for the detected rate
                    self.add_to_roll_curve(act_ang, act_rate)

                    # # If we did not move enough, then use this rate for the angle
                    # if abs_deg > act_ang:
                    #     # Update the existing point as well
                    #     rat = act_ang / abs_deg
                    #     if rate:
                    #         self.add_to_roll_curve(abs_deg, rate * rat)

        # Return compass/target data or None
        return off

    def pitch_and_yaw(self, p_deg: float, y_deg: float, auto_tune: bool = False, p_cur_deg: float = 0.0, y_cur_deg: float = 0.0) -> CompassTargetOffset | None:
        """ Pitch in deg. (> 0.0 for pitch up, < 0.0 for pitch down)
        @param deg: The angle to turn in degrees
        @param auto_tune: Enable auto-tuning of ship
        @param cur_deg: Our current angle used for tuning
        @return: N/A.
        """
        close = 0.1
        p_abs_deg = abs(p_deg)
        y_abs_deg = abs(y_deg)
        p_htime = p_abs_deg / self.ap.pitchrate
        y_htime = y_abs_deg / self.ap.yawrate
        
        if self.ap.speed_demand is None:
            self.ap.set_throttle_75()

        # Get the rate for the current angle
        p_rate = self.get_pitch_rate(p_deg)
        if p_rate:
            p_htime = p_abs_deg / p_rate
        y_rate = self.get_yaw_rate(y_deg)
        if y_rate:
            y_htime = y_abs_deg / y_rate

        # Check if we are pitching up or down and perform the movement.
        if p_deg > 0.0:
            self.keys.send_async('PitchUpButton', hold=p_htime)
        else:
            self.keys.send_async('PitchDownButton', hold=p_htime)

        if y_deg > 0.0:
            self.keys.send_async('YawRightButton', hold=y_htime)
        else:
            self.keys.send_async('YawLeftButton', hold=y_htime)
            
        # Calculate error
        # Calc the position we want to achieve
        sp = p_cur_deg - p_deg
        # Wait for ship to stabilize. Calc the delay from the angle 0 - 30 deg = 0.1 - 0.5 Sec. 30 deg is where the
        # rate no longer increases.
        p_dly = scale(p_abs_deg, 0.0, 30.0, 0.3, 0.6, True) + p_htime
        y_dly = scale(y_abs_deg, 0.0, 30.0, 0.5, 1.0, True) + y_htime
        sleep(max(p_dly,y_dly))

        # Take current reading
        off = self.ap.get_compass_target_offset()
        if off and False:
            if auto_tune:
                # Add angle and time to curve
                p_act_ang = abs(p_cur_deg - off['pit'])
                p_act_rate = p_act_ang / p_htime
                # Add a new point for the detected rate
                self.add_to_pitch_curve(p_act_ang, p_act_rate)

                # If we did not move enough, then use this rate for the angle
                if p_abs_deg > p_act_ang:
                    # Update the existing point as well
                    rat = p_act_ang / p_abs_deg
                    if p_rate:
                        self.add_to_pitch_curve(p_abs_deg, p_rate * rat)

                # Add angle and time to curve
                y_act_ang = abs(y_cur_deg - off['yaw'])
                y_act_rate = y_act_ang / y_htime
                # Add a new point for the detected rate
                self.add_to_yaw_curve(y_act_ang, y_act_rate)

                # If we did not move enough, then use this rate for the angle
                if y_abs_deg > y_act_ang:
                    # Update the existing point as well
                    rat = y_act_ang / y_abs_deg
                    if y_rate:
                        self.add_to_yaw_curve(y_abs_deg, y_rate * rat)

        # Return compass/target data or None
        return off

    def pitch_up_down(self, deg: float, auto_tune: bool = False, cur_deg: float = 0.0, cur_offset: CompassTargetOffset | None = None) -> CompassTargetOffset | None:
        """ Pitch in deg. (> 0.0 for pitch up, < 0.0 for pitch down)
        @param deg: The angle to turn in degrees
        @param auto_tune: Enable auto-tuning of ship
        @param cur_deg: Our current angle used for tuning
        @return: N/A.
        """
        close = 0.1
        abs_deg = abs(deg)
        htime = abs_deg / self.ap.pitchrate

        if self.ap.speed_demand is None:
            self.ap.set_throttle_75()

        # Get the rate for the current angle
        rate = self.get_pitch_rate(deg)
        if rate:
            htime = abs_deg / rate

        # Check if we are pitching up or down and perform the movement.
        if deg > 0.0:
            self.keys.send('PitchUpButton', hold=htime)
        else:
            self.keys.send('PitchDownButton', hold=htime)

        # Calculate error
        # Calc the position we want to achieve
        sp = cur_deg - deg
        # Wait for ship to stabilize. Calc the delay from the angle 0 - 30 deg = 0.1 - 0.5 Sec. 30 deg is where the
        # rate no longer increases.
        dly = scale(abs_deg, 0.0, 30.0, 0.3, 0.6, True)
        sleep(dly)

        # # Get first reference
        # off = self.ap.get_compass_target_offset()
        # if not off:
        #     return None
        #
        # # Wait until we stop moving, up to a max time
        # timeout = 1.0
        # start_time = time.time()
        # while (time.time() - start_time) < timeout:
        #     off_last = off
        #     off = self.ap.get_compass_target_offset()
        #     if not off:
        #         return None
        #     # Has target stopped moving?
        #     if abs(off['pit'] - off_last['pit']) < 0.25:
        #         print(f"pit ang: {abs_deg} delay time: {time.time() - start_time}")
        #         break

        # Take current reading
        off = self.ap.get_compass_target_offset()
        if off and cur_offset:
            if auto_tune:
                # Only autotune if the previous and current offsets used both compass or both target, but not a mix.
                found = False
                tar_deg = 0.0
                cur_tar_deg = 0.0
                act_ang = 0.0
                act_rate = 0.0
                if off['target_offset']['conf'] > 0.0 and cur_offset['target_offset']['conf'] > 0.0:
                    tar_deg = off['target_offset']['pit']
                    cur_tar_deg = cur_offset['target_offset']['pit']

                    # Add angle and time to curve
                    act_ang = abs(cur_deg - off['pit'])
                    act_rate = act_ang / htime

                    found = True
                    self.ap_ckb('log', f'pitch_up_down: Target-Target tuning.')

                elif off['compass_offset']['conf'] > 0.0 and cur_offset['compass_offset']['conf'] > 0.0:
                    tar_deg = off['compass_offset']['pit']
                    cur_tar_deg = cur_offset['compass_offset']['pit']

                    # Add angle and time to curve
                    act_ang = abs(cur_deg - off['pit'])
                    act_rate = act_ang / htime

                    # Don't include compass detection for small angles
                    if act_ang > 30.0:
                        found = True
                        self.ap_ckb('log', f'pitch_up_down: Compass-Compass tuning.')

                if found:
                    # Add a new point for the detected rate
                    self.add_to_pitch_curve(act_ang, act_rate)

                    # # If we did not move enough, then use this rate for the angle
                    # if abs_deg > act_ang:
                    #     # Update the existing point as well
                    #     rat = act_ang / abs_deg
                    #     if rate:
                    #         self.add_to_pitch_curve(abs_deg, rate * rat)

        # Return compass/target data or None
        return off

    def yaw_right_left(self, deg: float, auto_tune: bool = False, cur_deg: float = 0.0, cur_offset: CompassTargetOffset | None = None) -> CompassTargetOffset | None:
        """ Yaw in deg. (> 0.0 for yaw right, < 0.0 for yaw left)
        @param deg: The angle to turn in degrees
        @param auto_tune: Enable auto-tuning of ship
        @param cur_deg: Our current angle used for tuning
        @return: N/A.
        """
        close = 0.1
        abs_deg = abs(deg)
        htime = abs_deg / self.ap.yawrate

        if self.ap.speed_demand is None:
            self.ap.set_throttle_75()

        # Get the rate for the current angle
        rate = self.get_yaw_rate(deg)
        if rate:
            htime = abs_deg / rate

        # Check if we are yawing right or left and perform the movement.
        if deg > 0.0:
            self.keys.send('YawRightButton', hold=htime)
        else:
            self.keys.send('YawLeftButton', hold=htime)

        # Calculate error
        # Auto-tune if necessary
        # Calc the position we want to achieve
        sp = cur_deg - deg
        # Wait for ship to stabilize. Calc the delay from the angle 0 - 30 deg = 0.1 - 0.4 Sec. 30 deg is where the
        # rate no longer increases.
        dly = scale(abs_deg, 0.0, 30.0, 0.5, 1.0, True)
        sleep(dly)

        # # Get first reference
        # off = self.ap.get_compass_target_offset()
        # if not off:
        #     return None
        #
        # # Wait until we stop moving, up to a max time
        # timeout = 1.0
        # start_time = time.time()
        # while (time.time() - start_time) < timeout:
        #     off_last = off
        #     off = self.ap.get_compass_target_offset()
        #     if not off:
        #         return None
        #     # Has target stopped moving?
        #     if abs(off['yaw'] - off_last['yaw']) < 0.25:
        #         print(f"yaw ang: {abs_deg} delay time: {time.time() - start_time}")
        #         break

        # Take current reading
        off = self.ap.get_compass_target_offset()
        if off and cur_offset:
            if auto_tune:
                # Only autotune if the previous and current offsets used both compass or both target, but not a mix.
                found = False
                tar_deg = 0.0
                cur_tar_deg = 0.0
                act_ang = 0.0
                act_rate = 0.0
                if off['target_offset']['conf'] > 0.0 and cur_offset['target_offset']['conf'] > 0.0:
                    tar_deg = off['target_offset']['yaw']
                    cur_tar_deg = cur_offset['target_offset']['yaw']

                    # Add angle and time to curve
                    act_ang = abs(cur_deg - off['yaw'])
                    act_rate = act_ang / htime

                    found = True
                    self.ap_ckb('log', f'yaw_right_left: Target-Target tuning.')

                elif off['compass_offset']['conf'] > 0.0 and cur_offset['compass_offset']['conf'] > 0.0:
                    tar_deg = off['compass_offset']['yaw']
                    cur_tar_deg = cur_offset['compass_offset']['yaw']

                    # Add angle and time to curve
                    act_ang = abs(cur_deg - off['yaw'])
                    act_rate = act_ang / htime

                    # Don't include compass detection for small angles
                    if act_ang > 30.0:
                        found = True
                        self.ap_ckb('log', f'yaw_right_left: Compass-Compass tuning.')

                if found:
                    # Add a new point for the detected rate
                    self.add_to_yaw_curve(act_ang, act_rate)

                    # # If we did not move enough, then use this rate for the angle
                    # if abs_deg > act_ang:
                    #     # Update the existing point as well
                    #     rat = act_ang / abs_deg
                    #     if rate:
                    #         self.add_to_yaw_curve(abs_deg, rate * rat)

        # Return compass/target data or None
        return off

    def ship_calibrate_roll(self):
        """ Performs ship roll tuning by pitching 360 degrees.
        If the ship does not rotate enough, decrease the roll value.
        If the ship rotates too much, increase the roll value.
        """
        self.ap_ckb('log', "Starting Roll Tuning.")

        if not self.ap.speed_demand or self.ap.speed_demand == '':
            self.ap_ckb('log', "WARNING: Set speed before tuning.")
            return

        if not self.ap.current_ship_cfg:
            return

        if self.ap.speed_demand not in self.ap.current_ship_cfg:
            self.ap.current_ship_cfg[self.ap.speed_demand] = dict()

        # Clear existing data
        self.ap.current_ship_cfg[self.ap.speed_demand]['RollRate'] = dict()

        test_time = 0.05
        delta = 0.0
        for targ_ang in [2.0, 3.0, 5.0, 8.0, 13.0, 21.0, 34.0, 55.0, 89.0, 144.0]:
            while 1:
                set_focus_elite_window()
                off = self.ap.get_compass_target_offset()
                if not off:
                    break

                # Clear the overlays before moving
                if self.ap.debug_overlay:
                    self.ap.overlay.overlay_remove_rect('compass')
                    self.ap.overlay.overlay_remove_floating_text('compass')
                    self.ap.overlay.overlay_remove_floating_text('nav')
                    self.ap.overlay.overlay_remove_floating_text('nav_beh')
                    self.ap.overlay.overlay_remove_floating_text('compass_rpy')
                    self.ap.overlay.overlay_paint()

                if off['roll'] > 0:
                    self.keys.send('RollRightButton', hold=test_time)
                else:
                    self.keys.send('RollLeftButton', hold=test_time)

                sleep(1)

                off2: CompassTargetOffset = self.ap.get_compass_target_offset()
                if not off2:
                    break

                delta_lst = delta
                delta = round(abs(off2['roll'] - off['roll']), 1)

                test_time = test_time * 1.04
                rate = round(delta / test_time, 2)
                if delta >= targ_ang and delta > delta_lst:
                    self.ap.current_ship_cfg[self.ap.speed_demand]['RollRate'][str(delta)] = rate

                    print(f"Roll Angle: {round(delta, 1)}: Time: {round(test_time, 2)} Rate: {rate}")
                    self.ap_ckb('log', f"Roll Angle: {round(delta, 1)}: Time: {round(test_time, 2)} Rate: {rate}")
                    break
                else:
                    print(f"Ignored Roll Angle: {round(delta, 1)}: Time: {round(test_time, 2)} Rate: {rate}")

        self.ap_ckb('log', "Completed Roll Tuning. Remember to Save.")

    def ship_calibrate_pitch(self):
        """ Performs a ship pitch tuning by pitching 360 degrees.
        If the ship does not rotate enough, decrease the pitch value.
        If the ship rotates too much, increase the pitch value.
        """
        self.ap_ckb('log', "Starting Pitch Tuning.")

        if not self.ap.speed_demand or self.ap.speed_demand == '':
            self.ap_ckb('log', "WARNING: Set speed before tuning.")
            return

        if not self.ap.current_ship_cfg:
            return

        if self.ap.speed_demand not in self.ap.current_ship_cfg:
            self.ap.current_ship_cfg[self.ap.speed_demand] = dict()

        # Clear existing data
        self.ap.current_ship_cfg[self.ap.speed_demand]['PitchRate'] = dict()

        test_time = 0.05
        delta = 0.0
        for targ_ang in [0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 16.0, 32.0, 60.0, 90.0, 120.0]:
            while 1:
                set_focus_elite_window()
                off = self.ap.get_compass_target_offset()
                if not off:
                    print(f"Target lost")
                    break

                # Clear the overlays before moving
                if self.ap.debug_overlay:
                    self.ap.overlay.overlay_remove_rect('target')
                    self.ap.overlay.overlay_remove_floating_text('target')
                    self.ap.overlay.overlay_remove_floating_text('target_occ')
                    self.ap.overlay.overlay_remove_floating_text('target_rpy')
                    self.ap.overlay.overlay_paint()

                if off['pit'] > 0:
                    self.keys.send('PitchUpButton', hold=test_time)
                else:
                    self.keys.send('PitchDownButton', hold=test_time)

                sleep(1)

                off2: CompassTargetOffset = self.ap.get_compass_target_offset()
                if not off2:
                    print(f"Target lost")
                    break

                delta_lst = delta
                delta = round(abs(off2['pit'] - off['pit']), 1)

                test_time = test_time * 1.04
                rate = round(delta / test_time, 2)
                if delta >= targ_ang and delta > delta_lst:
                    self.ap.current_ship_cfg[self.ap.speed_demand]['PitchRate'][str(delta)] = rate

                    print(f"Pitch Angle: {delta}: Time: {round(test_time, 2)} Rate: {rate}")
                    self.ap_ckb('log', f"Pitch Angle: {delta}: Time: {round(test_time, 2)} Rate: {rate}")
                    break
                else:
                    print(f"Ignored Pitch Angle: {delta}: Time: {round(test_time, 2)} Rate: {rate}")

        self.ap_ckb('log', "Completed Pitch Tuning. Remember to Save.")

    def ship_calibrate_yaw(self):
        """ Performs a ship yaw tuning by pitching 360 degrees.
        If the ship does not rotate enough, decrease the yaw value.
        If the ship rotates too much, increase the yaw value.
        """
        self.ap_ckb('log', "Starting Yaw Tuning.")

        if not self.ap.speed_demand or self.ap.speed_demand == '':
            self.ap_ckb('log', "WARNING: Set speed before tuning.")
            return

        if not self.ap.current_ship_cfg:
            return

        if self.ap.speed_demand not in self.ap.current_ship_cfg:
            self.ap.current_ship_cfg[self.ap.speed_demand] = dict()

        # Clear existing data
        self.ap.current_ship_cfg[self.ap.speed_demand]['YawRate'] = dict()

        test_time = 0.07
        delta = 0.0
        for targ_ang in [0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 16.0, 32.0, 60.0, 90.0, 120.0]:
            while 1:
                set_focus_elite_window()
                off = self.ap.get_compass_target_offset()
                if not off:
                    break

                # Clear the overlays before moving
                if self.ap.debug_overlay:
                    self.ap.overlay.overlay_remove_rect('target')
                    self.ap.overlay.overlay_remove_floating_text('target')
                    self.ap.overlay.overlay_remove_floating_text('target_occ')
                    self.ap.overlay.overlay_remove_floating_text('target_rpy')
                    self.ap.overlay.overlay_paint()

                if off['yaw'] > 0:
                    self.keys.send('YawRightButton', hold=test_time)
                else:
                    self.keys.send('YawLeftButton', hold=test_time)

                sleep(1)

                off2: CompassTargetOffset = self.ap.get_compass_target_offset()
                if not off2:
                    break

                delta_lst = delta
                delta = round(abs(off2['yaw'] - off['yaw']), 1)

                test_time = test_time * 1.05
                rate = round(delta / test_time, 2)
                if delta >= targ_ang and delta > delta_lst:
                    self.ap.current_ship_cfg[self.ap.speed_demand]['YawRate'][str(delta)] = rate

                    print(f"Yaw Angle: {delta}: Time: {round(test_time, 2)} Rate: {rate}")
                    self.ap_ckb('log', f"Yaw Angle: {delta}: Time: {round(test_time, 2)} Rate: {rate}")
                    break
                else:
                    print(f"Ignored Yaw Angle: {delta}: Time: {round(test_time, 2)} Rate: {rate}")

        self.ap_ckb('log', "Completed Yaw Tuning. Remember to Save.")

    def ship_tst_roll(self, angle: float):
        """ Performs a ship roll test by pitching 360 degrees.
        If the ship does not rotate enough, decrease the roll value.
        If the ship rotates too much, increase the roll value.
        @param angle: The angle to move in degrees.
        @return: N/A
        """
        # if not self.ap.status.get_flag(FlagsSupercruise):
        #     self.ap_ckb('log', "Enter Supercruise and try again.")
        #     return
        #
        # if self.ap.jn.ship_state()['target'] is None:
        #     self.ap_ckb('log', "Select a target system and try again.")
        #     return

        set_focus_elite_window()
        sleep(0.25)
        # self.ap.set_speed_50()
        self.roll_clockwise_anticlockwise(angle)

    def ship_tst_pitch(self, angle: float):
        """ Performs a ship pitch test by pitching 360 degrees.
        If the ship does not rotate enough, decrease the pitch value.
        If the ship rotates too much, increase the pitch value.
        @param angle: The angle to move in degrees.
        @return: N/A
        """
        # if not self.ap.status.get_flag(FlagsSupercruise):
        #     self.ap_ckb('log', "Enter Supercruise and try again.")
        #     return
        #
        # if self.ap.jn.ship_state()['target'] is None:
        #     self.ap_ckb('log', "Select a target system and try again.")
        #     return

        set_focus_elite_window()
        sleep(0.25)
        # self.ap.set_speed_50()
        self.pitch_up_down(angle)

    def ship_tst_yaw(self, angle: float):
        """ Performs a ship yaw test by pitching 360 degrees.
        If the ship does not rotate enough, decrease the yaw value.
        If the ship rotates too much, increase the yaw value.
        @param angle: The angle to move in degrees.
        @return: N/A
        """
        # if not self.ap.status.get_flag(FlagsSupercruise):
        #     self.ap_ckb('log', "Enter Supercruise and try again.")
        #     return
        #
        # if self.ap.jn.ship_state()['target'] is None:
        #     self.ap_ckb('log', "Select a target system and try again.")
        #     return

        set_focus_elite_window()
        sleep(0.25)
        # self.ap.set_speed_50()
        self.yaw_right_left(angle)

    def get_yaw_rate(self, deg: float) -> float | None:
        """
        Gets the yaw rate for the current target angle at the current throttle value.
        :param deg: The current target angle (deg).
        :return: The roll rate (deg/s)
        """
        abs_deg = abs(deg)
        ratio_val = None

        throttle_demand = self.get_throttle_demand_arrays()
        if throttle_demand:
            # Interpolate in curve
            ratio_val: float = np.interp(abs_deg, throttle_demand['Yaw_Xs'], throttle_demand['Yaw_Ys'])
            # Check if we are outside the data set and extrapolate
            if ratio_val == throttle_demand['Yaw_Ys'][0] or ratio_val == throttle_demand['Yaw_Ys'][-1]:
                # Extrapolate from the end points.
                ratio_val = scale(abs_deg, throttle_demand['Yaw_Xs'][0], throttle_demand['Yaw_Xs'][-1],
                                  throttle_demand['Yaw_Ys'][0], throttle_demand['Yaw_Ys'][-1], False)

            # self.ap_ckb('log', f"Yaw demand: {round(deg, 1)}. Interp value: {round(ratio_val, 2)} deg/s")
            return ratio_val

        return ratio_val

    def get_throttle_demand_arrays(self) -> ThrottleDemandArrays | None:
        """
        Gets the current RPY tuning curve for the current ship. Or None if neither are valid.
        @return: The ThrottleDemand dict containing the RPY curves:
            {   'RollRate': dict[str, float],
                'PitchRate': dict[str, float],
                'YawRate': dict[str, float] }
        """
        # Check if a ship config loaded
        if self.ap.current_ship_cfg:
            # Check the throttle demand is in the ship config
            if self.ap.speed_demand in self.ap.current_ship_cfg:
                # Select the throttle demand

                td = self.ap.current_ship_cfg[self.ap.speed_demand]
                roll_rate = convert_curve_to_float(td['RollRate'])
                pitch_rate = convert_curve_to_float(td['PitchRate'])
                yaw_rate = convert_curve_to_float(td['YawRate'])

                if roll_rate and pitch_rate and yaw_rate:
                    roll_xs = list(roll_rate.keys())
                    roll_ys = list(roll_rate.values())
                    roll_ys = list(moving_average(roll_ys))
                    pitch_xs = list(pitch_rate.keys())
                    pitch_ys = list(pitch_rate.values())
                    pitch_ys = list(moving_average(pitch_ys))
                    yaw_xs = list(yaw_rate.keys())
                    yaw_ys = list(yaw_rate.values())
                    yaw_ys = list(moving_average(yaw_ys))
                    throttle_demand: ThrottleDemandArrays = {'Roll_Xs': roll_xs, 'Roll_Ys': roll_ys,
                                                         'Pitch_Xs': pitch_xs, 'Pitch_Ys': pitch_ys,
                                                         'Yaw_Xs': yaw_xs,'Yaw_Ys': yaw_ys}
                    return throttle_demand

        return None

    def get_roll_rate(self, deg: float) -> float | None:
        """
        Gets the roll rate for the current target angle at the current throttle value.
        :param deg: The current target angle (deg).
        :return: The roll rate (deg/s)
        """
        abs_deg = abs(deg)
        ratio_val = None

        throttle_demand = self.get_throttle_demand_arrays()
        if throttle_demand:
            # Interpolate in curve
            ratio_val: float = np.interp(abs_deg, throttle_demand['Roll_Xs'], throttle_demand['Roll_Ys'])
            # Check if we are outside the data set and extrapolate
            if ratio_val == throttle_demand['Roll_Ys'][0] or ratio_val == throttle_demand['Roll_Ys'][-1]:
                # Extrapolate from the end points.
                ratio_val = scale(abs_deg, throttle_demand['Roll_Xs'][0], throttle_demand['Roll_Xs'][-1],
                                  throttle_demand['Roll_Ys'][0], throttle_demand['Roll_Ys'][-1], False)

            # self.ap_ckb('log', f"Roll demand: {round(deg, 1)}. Interp value: {round(ratio_val, 2)} deg/s")
            return ratio_val

        return ratio_val

    def get_pitch_rate(self, deg: float) -> float | None:
        """
        Gets the pitch rate for the current target angle at the current throttle value.
        :param deg: The current target angle (deg).
        :return: The roll rate (deg/s)
        """
        abs_deg = abs(deg)
        ratio_val = None

        throttle_demand = self.get_throttle_demand_arrays()
        if throttle_demand:
            # Interpolate in curve
            ratio_val: float = np.interp(abs_deg, throttle_demand['Pitch_Xs'], throttle_demand['Pitch_Ys'])
            # Check if we are outside the data set and extrapolate
            if ratio_val == throttle_demand['Pitch_Ys'][0] or ratio_val == throttle_demand['Pitch_Ys'][-1]:
                # Extrapolate from the end points.
                ratio_val = scale(abs_deg, throttle_demand['Pitch_Xs'][0], throttle_demand['Pitch_Xs'][-1],
                                  throttle_demand['Pitch_Ys'][0], throttle_demand['Pitch_Ys'][-1], False)

            # self.ap_ckb('log', f"Pitch demand: {round(deg, 1)}. Interp value: {round(ratio_val, 2)} deg/s")
            return ratio_val

        return ratio_val



    def roll_and_pitch(self, r_deg: float, p_deg: float, auto_tune: bool = False, r_cur_deg: float = 0.0, p_cur_deg: float = 0.0) -> CompassTargetOffset | None:
        """ Roll in deg. (> 0.0 for roll right, < 0.0 for roll left)
        @param r_deg: The angle to turn in degrees
        @param p_deg: The angle to turn in degrees
        @param auto_tune: Enable auto-tuning of ship
        @param cur_deg: Our current angle used for tuning
        @return: N/A.
        """
        r_abs_deg = abs(r_deg)
        p_abs_deg = abs(p_deg)
        r_htime = r_abs_deg / self.ap.rollrate
        p_htime = p_abs_deg / self.ap.pitchrate

        if self.ap.speed_demand is None:
            self.ap.set_throttle_75()

        # Get the rate for the current angle
        r_rate = self.get_roll_rate(r_deg)
        if r_rate:
            r_htime = r_abs_deg / r_rate
        p_rate = self.get_pitch_rate(p_deg)
        if p_rate:
            p_htime = p_abs_deg / p_rate

        # Check if we are rolling right or left and perform the movement.
        if r_deg > 0.0:
            self.keys.send('RollRightButton', hold=r_htime) # We don't use async because we need roll to complete first
        else:
            self.keys.send('RollLeftButton', hold=r_htime) # We don't use async because we need roll to complete first

        if p_deg > 0.0:
            self.keys.send('PitchUpButton', hold=p_htime)
        else:
            self.keys.send('PitchDownButton', hold=p_htime)

        # Calculate error
        # Calc the position we want to achieve
        sp = r_cur_deg - r_deg
        # Wait for ship to stabilize. Calc the delay from the angle 0 - 45 deg = 0.1 - 0.75 Sec. 45 deg is where the
        # rate no longer increases.
        r_dly = scale(r_abs_deg, 0.0, 45.0, 0.275, 0.75, True) + r_htime
        p_dly = scale(p_abs_deg, 0.0, 30.0, 0.3, 0.6, True) + p_htime
        sleep(max(r_dly,p_dly))

        # Take current reading
        off = self.ap.get_compass_target_offset()
        if off and False:
            if auto_tune:
                # Add angle and time to curve
                r_act_ang = abs(r_cur_deg - off['roll'])
                r_act_rate = r_act_ang / r_htime
                # Add a new point for the detected rate
                self.add_to_roll_curve(r_act_ang, r_act_rate)

                # If we did not move enough, then use this rate for the angle
                if r_abs_deg > r_act_ang:
                    # Update the existing point as well
                    rat = r_act_ang / r_abs_deg
                    if r_rate:
                        self.add_to_roll_curve(r_abs_deg, r_rate * rat)

                # Add angle and time to curve
                p_act_ang = abs(p_cur_deg - off['pit'])
                p_act_rate = p_act_ang / p_htime
                # Add a new point for the detected rate
                self.add_to_pitch_curve(p_act_ang, p_act_rate)

                # If we did not move enough, then use this rate for the angle
                if p_abs_deg > p_act_ang:
                    # Update the existing point as well
                    rat = p_act_ang / p_abs_deg
                    if p_rate:
                        self.add_to_pitch_curve(p_abs_deg, p_rate * rat)

        # Return compass/target data or None
        return off


def main():
    pass


if __name__ == "__main__":
    main()
