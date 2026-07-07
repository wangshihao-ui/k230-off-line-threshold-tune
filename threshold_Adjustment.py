import time
import math
import os        # 操作系统接口
import gc        # 垃圾回收
import sys       # 系统功能
import image

# 导入媒体处理库
from media.sensor import *   # 摄像头传感器
from media.display import *  # 显示屏驱动
from media.media import *    # 媒体管理器


from machine import TOUCH, Timer, Pin, FPIOA
from time import ticks_ms  # 毫秒计时

# ==================== 全局变量初始化 ====================
sensor = None
flag = 0             # 程序状态标志：0=正常检测，2=阈值编辑模式
touch_counter = 0    # 触摸计数器，用于长按检测
img = None           # 当前图像对象

# 矩形检测参数
rect_params = {
    'angle_tolerance': 10,
    'parallel_tolerance': 10,
    'length_tolerance': 0.3,
    'area_perimeter_min': 0.02,
    'area_perimeter_max': 0.20,
}

try:
    # ==================== 摄像头初始化模块 ====================
    print("camera_test")

    sensor = Sensor(width=1920, height=1080)
    sensor.reset()

    sensor.set_framesize(width=800, height=480)
    sensor.set_pixformat(Sensor.RGB565)
    Display.init(Display.ST7701, to_ide=True, width=800, height=480)
    # 设置摄像头翻转
    sensor.set_vflip(True)
    sensor.set_hmirror(True)
    MediaManager.init()
    sensor.run()

    # ==================== 配置参数模块 ====================
    # 初始化触控屏（编号0）
    tp = TOUCH(0)

    # 阈值字典：存储矩形和红色色块的检测阈值
    threshold_dict = {
        'rect': [(73, 103)],
        'red_point': [(31, 53, 19, 46, -2, 35)]
    }

    # ==================== 显示函数模块 ====================
    def vector_length(v):
        return math.sqrt(v[0]**2 + v[1]**2)

    def cross_product(v1, v2):
        return v1[0]*v2[1] - v1[1]*v2[0]

    def angle_between_vectors(v1, v2):
        len1 = vector_length(v1)
        len2 = vector_length(v2)
        if len1 == 0 or len2 == 0:
            return 90
        dot = v1[0]*v2[0] + v1[1]*v2[1]
        cos_angle = abs(dot) / (len1 * len2)
        cos_angle = max(-1, min(1, cos_angle))
        return math.degrees(math.acos(cos_angle))

    def parallel_check(v1, v2):
        len1 = vector_length(v1)
        len2 = vector_length(v2)
        if len1 == 0 or len2 == 0:
            return 90
        cross = abs(cross_product(v1, v2))
        angle = math.degrees(math.asin(min(1, cross / (len1 * len2))))
        return angle

    def rects_equal(r1, r2, tolerance=20):
        if r1 is None or r2 is None:
            return False
        c1 = r1.corners()
        c2 = r2.corners()
        for i in range(4):
            if abs(c1[i][0] - c2[i][0]) > tolerance or abs(c1[i][1] - c2[i][1]) > tolerance:
                return False
        return True

    def validate_rectangle(rect, params):
        corners = rect.corners()
        if len(corners) != 4:
            return False
        p0, p1, p2, p3 = corners[0], corners[1], corners[2], corners[3]
        v01 = (p1[0] - p0[0], p1[1] - p0[1])
        v12 = (p2[0] - p1[0], p2[1] - p1[1])
        v23 = (p3[0] - p2[0], p3[1] - p2[1])
        v30 = (p0[0] - p3[0], p0[1] - p3[1])

        angle_tol = params['angle_tolerance']
        for v_a, v_b in [(v01, v12), (v12, v23), (v23, v30), (v30, v01)]:
            angle = angle_between_vectors(v_a, v_b)
            if not (90 - angle_tol <= angle <= 90 + angle_tol):
                return False

        parallel_tol = params['parallel_tolerance']
        if parallel_check(v01, v23) > parallel_tol or parallel_check(v12, v30) > parallel_tol:
            return False

        len01 = vector_length(v01)
        len12 = vector_length(v12)
        len23 = vector_length(v23)
        len30 = vector_length(v30)
        length_tol = params['length_tolerance']
        if max(len01, len23) > 0 and abs(len01 - len23) / max(len01, len23) > length_tol:
            return False
        if max(len12, len30) > 0 and abs(len12 - len30) / max(len12, len30) > length_tol:
            return False

        perimeter = len01 + len12 + len23 + len30
        area = abs(cross_product(v01, v12)) / 2 + abs(cross_product(v23, v30)) / 2
        if perimeter > 0:
            ratio = area / (perimeter ** 2)
            if not (params['area_perimeter_min'] <= ratio <= params['area_perimeter_max']):
                return False
        return True

    # 功能：将图像显示到屏幕上，自动缩放适配800x480分辨率
    def show_img_2_screen():
        global img
        img.compress_for_ide()
        Display.show_image(img, 0, 0)

    # ==================== 触控按键识别模块 ====================
    # 左侧6个滑块：调节阈值下限
    # 右侧6个滑块：调节阈值上限
    # 顶部按钮：return(返回), change(切换)
    # 底部按钮：reset(归位), save(保存)
    LEFT_W = 160
    RIGHT_X = 800 - 160
    BTN_H = 40
    SLIDER_TOP = 60
    SCREEN_H = 480

    def witch_key(x, y):
        if x < LEFT_W:
            if y < BTN_H:
                return "return"
            if y > SCREEN_H - BTN_H:
                return "reset"
            if y <= SLIDER_TOP:
                return None
            if (y - SLIDER_TOP) % 60 < 40:
                return str((y - SLIDER_TOP) // 60)
        elif x > RIGHT_X:
            if y < BTN_H:
                return "change"
            if y > SCREEN_H - BTN_H:
                return "save"
            if y <= SLIDER_TOP:
                return None
            if (y - SLIDER_TOP) % 60 < 40:
                return str((y - SLIDER_TOP) // 60 + 6)
        return None

    # ==================== 按钮绘制模块 ====================
    # 功能：在屏幕上绘制阈值编辑界面的所有按钮
    def draw_threshold_buttons(img, button_color, text_color):
        # 只绘制左右两侧的背景区域，中间区域留给双画面显示
        # 左侧背景
        img.draw_rectangle(0, 0, 160, 480, color=(255, 255, 255), thickness=2, fill=True)
        # 右侧背景
        img.draw_rectangle(640, 0, 160, 480, color=(255, 255, 255), thickness=2, fill=True)

        # 功能按钮：(x, y, text)
        func_buttons = [
            (0, 0, "return"),
            (0, 480 - 40, "reset"),
            (800 - 160, 0, "change"),
            (800 - 160, 480 - 40, "save"),
        ]
        for bx, by, btext in func_buttons:
            img.draw_rectangle(bx, by, 160, 40, color=button_color, thickness=2, fill=True)
            img.draw_string_advanced(bx + 50, by, 30, btext, color=text_color)

        # 绘制12个滑块按钮（左右各6个）
        for j in [0, 800 - 160]:
            for i in range(60, 420, 60):
                img.draw_rectangle(j, i, 160, 40, color=button_color, thickness=2, fill=True)

    # ==================== 主循环模块 ====================
    clock = time.clock()  # FPS计时器

    while True:
        clock.tick()  # 更新FPS计时器
        os.exitpoint()  # 检查退出点
        # 从摄像头通道0捕获图像
        img = sensor.snapshot(chn=CAM_CHN_ID_0)

        # ==================== 状态0：正常检测模式 ====================
        if flag == 0:
            # 1. 矩形检测模块
            img_gray = img.to_grayscale(copy=True)
            rect_thresholds = threshold_dict.get('rect', [])
            if rect_thresholds:
                img_gray = img_gray.binary(rect_thresholds)
            rects = img_gray.find_rects(threshold=10000)

            valid_rects = []
            for rect in rects:
                if validate_rectangle(rect, rect_params):
                    valid_rects.append(rect)

            current_rect = None
            if valid_rects:
                current_rect = max(valid_rects, key=lambda r: r.rect()[2] * r.rect()[3])

            if current_rect:
                corner = current_rect.corners()
                for i in range(4):
                    p1 = corner[i]
                    p2 = corner[(i + 1) % 4]
                    img.draw_line(p1[0], p1[1], p2[0], p2[1], color=(255, 0, 0), thickness=5)

            # 2. 红色色块检测模块
            # 获取红色阈值列表
            red_thresholds = threshold_dict['red_point']
            # 检测色块，过滤小面积和低像素的噪声
            blobs = img.find_blobs(red_thresholds, pixels_threshold=500, area_threshold=500)

            # 绘制最大红色色块
            if blobs:
                max_blob = max(blobs, key=lambda b: b[2] * b[3])
                img.draw_rectangle(max_blob[0], max_blob[1], max_blob[2], max_blob[3], color=(0, 255, 0), thickness=3)

            # 3. 信息显示模块
            # 显示FPS
            img.draw_string_advanced(50, 50, 40, "fps:{}".format(clock.fps()), color=(255, 0, 0))

            # 显示图像到屏幕（自动压缩缩放）
            show_img_2_screen()

        # ==================== 状态2：阈值编辑模式 ====================
        elif flag == 2:
            # 设置按钮颜色
            button_color = (150, 150, 150)  # 灰色
            text_color = (0, 0, 0)  # 黑色

            # 初始化阈值模式列表和当前阈值
            threshold_mode_lst = list(threshold_dict.keys())
            threshold_mode = 'rect'  # 默认编辑矩形阈值

            # 从保存的阈值中初始化当前阈值
            def load_threshold_current(mode):
                saved = threshold_dict.get(mode, [])
                if saved and len(saved) > 0:
                    t = saved[0]
                    if mode == 'rect':
                        return [t[0], t[1], 0, 255, 0, 255]
                    elif mode == 'red_point':
                        return [t[0] + 128, t[1] + 128, t[2] + 128, t[3] + 128, t[4] + 128, t[5] + 128]
                return [0, 255, 0, 255, 0, 255]

            threshold_current = load_threshold_current(threshold_mode)

            # ==================== 阈值编辑循环 ====================
            while True:
                # 捕获图像
                img_ = sensor.snapshot(chn=CAM_CHN_ID_0)

                # 保存原始图像副本用于上方显示
                img_original = img_.copy()

                # 根据模式进行二值化处理
                if threshold_mode == 'rect':
                    # 矩形模式：灰度二值化
                    img_binary = img_.to_grayscale(copy=True)
                    img_binary = img_binary.binary([threshold_current[:2]])
                    img_binary = img_binary.to_rgb565()
                elif threshold_mode == 'red_point':
                    # 红色模式：LAB颜色空间二值化
                    img_binary = img_.copy()
                    img_binary = img_binary.binary([[i - 128 for i in threshold_current]])
                    img_binary = img_binary.to_rgb565()

                # 创建显示图像（800x480）
                img = image.Image(800, 480, image.RGB565)
                # 绘制白色背景
                img.draw_rectangle(0, 0, 800, 480, color=(255, 255, 255), thickness=2, fill=True)

                # 计算缩放比例，使图像适应中间区域（480x180，上下各显示一个）
                display_width = 480
                display_height = 180
                scale_original = max(img_original.height() // display_height, img_original.width() // display_width) + 1
                scale_binary = max(img_binary.height() // display_height, img_binary.width() // display_width) + 1

                # 缩放原始图像
                img_original.midpoint_pool(scale_original, scale_original)
                # 缩放二值化图像
                img_binary.midpoint_pool(scale_binary, scale_binary)

                # 双图居中显示：(图像, y起始位置)
                for sub_img, y_base in [(img_original, 40), (img_binary, 240)]:
                    x_off = 160 + (480 - sub_img.width()) // 2
                    y_off = y_base + (display_height - sub_img.height()) // 2
                    img.draw_image(sub_img, x_off, y_off)

                # 绘制分隔线
                img.draw_line(160, 230, 640, 230, color=(100, 100, 100), thickness=2)

                # 绘制标签
                img.draw_string_advanced(165, 42, 20, "Original", color=(0, 0, 255))
                img.draw_string_advanced(165, 242, 20, "Binary", color=(0, 0, 255))

                # 绘制所有按钮
                draw_threshold_buttons(img, button_color, text_color)

                # 显示当前阈值数值（底部区域）
                if threshold_mode == 'rect':
                    # 灰度模式只显示Gray阈值
                    img.draw_string_advanced(200, 440, 25, "Gray: [{}, {}]".format(threshold_current[0], threshold_current[1]), color=(0, 0, 0))
                elif threshold_mode == 'red_point':
                    # LAB模式显示L、A、B三个通道阈值
                    img.draw_string_advanced(165, 440, 20, "L:[{},{}]".format(threshold_current[0], threshold_current[1]), color=(0, 0, 0))
                    img.draw_string_advanced(310, 440, 20, "A:[{},{}]".format(threshold_current[2], threshold_current[3]), color=(0, 0, 0))
                    img.draw_string_advanced(455, 440, 20, "B:[{},{}]".format(threshold_current[4], threshold_current[5]), color=(0, 0, 0))

                # 处理触控输入
                points = tp.read()
                if len(points) > 0:
                    button_ = witch_key(points[0].x, points[0].y)
                    if button_:
                        # 返回主模式
                        if button_ == "return":
                            flag = 0
                            time.sleep_ms(1000)
                            break
                        # 切换阈值模式
                        elif button_ == "change":
                            threshold_mode = threshold_mode_lst[(threshold_mode_lst.index(threshold_mode) + 1) % len(threshold_mode_lst)]
                            threshold_current = load_threshold_current(threshold_mode)
                            img.draw_rectangle(200, 200, 300, 40, color=button_color, thickness=2, fill=True)
                            img.draw_string_advanced(200, 200, 30, "adjust:{}".format(threshold_mode), color=text_color)
                            show_img_2_screen()
                            time.sleep_ms(2000)
                        # 归位所有滑块
                        elif button_ == "reset":
                            threshold_current = [0, 255, 0, 255, 0, 255]
                            img.draw_rectangle(200, 200, 300, 40, color=button_color, thickness=2, fill=True)
                            img.draw_string_advanced(200, 200, 30, "slider reset", color=text_color)
                            show_img_2_screen()
                            time.sleep_ms(2000)
                        # 保存当前阈值
                        elif button_ == "save":
                            if threshold_mode == 'red_point':
                                threshold_dict[threshold_mode] = [tuple([i - 128 for i in threshold_current])]
                            elif threshold_mode == 'rect':
                                threshold_dict[threshold_mode] = [tuple(threshold_current[:2])]
                            img.draw_rectangle(200, 200, 400, 40, color=button_color, thickness=2, fill=True)
                            img.draw_string_advanced(200, 200, 30, "save success!", color=text_color)
                            show_img_2_screen()
                            time.sleep_ms(1000)
                            flag = 0
                            break
                        # 调节滑块（0-5为下限，6-11为上限）
                        else:
                            try:
                                btn_idx = int(button_)
                                if btn_idx >= 6:
                                    threshold_current[btn_idx - 6] = min(255, threshold_current[btn_idx - 6] + 2)
                                elif btn_idx < 6:
                                    threshold_current[btn_idx] = max(0, threshold_current[btn_idx] - 2)
                                print(threshold_current)
                            except ValueError:
                                pass

                show_img_2_screen()

        # ==================== 触摸检测模块 ====================
        # 检测长按屏幕进入阈值编辑模式
        points = tp.read()
        if len(points) > 0:
            touch_counter += 1
            # 连续检测超过20次认为是长按
            if touch_counter > 20:
                flag = 2
                print(points[0].x)
        else:
            # 未触摸时计数器递减
            touch_counter -= 2
            touch_counter = max(0, touch_counter)

# ==================== 异常处理模块 ====================
except BaseException as e:
    print("Error:", e)
except KeyboardInterrupt as e:
    print("user stop:", e)
# ==================== 资源清理模块 ====================
finally:
    if sensor is not None:
        sensor.stop()  # 停止摄像头
        del sensor     # 删除对象
    Display.deinit()  # 关闭显示
    os.exitpoint(os.EXITPOINT_ENABLE_SLEEP)  # 启用休眠
    time.sleep_ms(100)  # 短暂延时
    MediaManager.deinit()  # 关闭媒体管理器
