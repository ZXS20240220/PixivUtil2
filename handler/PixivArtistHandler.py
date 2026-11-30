# -*- coding: utf-8 -*-
import gc
import sys
import traceback

from colorama import Fore, Style

import common.PixivBrowserFactory as PixivBrowserFactory
import common.PixivConstant as PixivConstant
import handler.PixivDownloadHandler as PixivDownloadHandler
import common.PixivHelper as PixivHelper
import handler.PixivImageHandler as PixivImageHandler
from common.PixivException import PixivException


def process_member(
    caller,
    config,
    member_id,
    user_dir="",
    page=1,
    end_page=0,
    bookmark=False,
    tags=None,
    title_prefix="",
    bookmark_count=None,
    notifier=None,
    anchor_image_id=None,
    anchor_file=None,
    result_dict=None,
    callbacks=None,
):
    # caller function/method
    # TODO: ideally to be removed or passed as argument
    db = caller.__dbManager__
    # np = caller.np
    # np_is_valid = caller.np_is_valid

    if notifier is None:
        notifier = PixivHelper.dummy_notifier

    list_page = None

    # 进度前缀(形如 "(50/112) ")来自调用方，附加到本行以便终端能看出处理进度
    prefix_txt = f"{str(title_prefix).strip()} " if title_prefix else ""
    msg = (
        Fore.YELLOW
        + Style.BRIGHT
        + f"{prefix_txt}Processing Member Id: {member_id}"
        + Style.RESET_ALL
    )
    PixivHelper.print_and_log("info", msg)
    notifier(type="MEMBER", message=msg)
    if page != 1:
        PixivHelper.print_and_log("info", f"Start Page: {page}")
    if end_page != 0:
        PixivHelper.print_and_log("info", f"End Page: {end_page}")
        if config.numberOfPage != 0:
            PixivHelper.print_and_log("info", "Number of page setting will be ignored")
    elif config.numberOfPage != 0:
        PixivHelper.print_and_log(
            "info", f"End Page from config: {config.numberOfPage}"
        )

    # calculate the offset for display properties
    offset = 48  # new offset for AJAX call
    offset_start = (page - 1) * offset
    offset_stop = end_page * offset

    try:
        no_of_images = 1
        is_avatar_downloaded = False
        flag = True
        updated_limit_count = 0
        image_id = -1
        last_downloaded_id = None
        last_downloaded_date = None
        stop_requested = False
        downloaded_count = 0
        skipped_count = 0
        artist = None
        artist_name = None
        anchor_found = False
        file_count_ref = [0]
        file_names_ref = []

        max_pages = None
        anchor_page_num = None
        is_paginated = False
        pre_scan_success = False
        while flag:
            page_start_downloaded_count = downloaded_count
            # 本页下载失败的图片数。失败时 downloaded_count 不增长,
            # 若不区分会被误判为"本页没有新图"而提前停止整作者扫描。
            page_failed_count = 0
            if end_page > 0:
                PixivHelper.print_and_log(None, f"Page {page} of {end_page}")
            caller.set_console_title(
                f"{title_prefix}MemberId: {member_id} Page: {page}"
            )
            # Try to get the member page
            while True:
                try:
                    artist, list_page = PixivBrowserFactory.getBrowser().getMemberPage(
                        member_id,
                        page,
                        bookmark,
                        tags,
                        r18mode=config.r18mode,
                        throw_empty_error=True,
                    )
                    break
                except PixivException as ex:
                    caller.ERROR_CODE = ex.errorCode
                    PixivHelper.print_and_log("info", f"Member ID ({member_id}): {ex}")
                    if ex.errorCode == PixivException.SERVER_ERROR:
                        if result_dict is not None:
                            result_dict["status"] = "error"
                            result_dict["error_occurred"] = True
                            result_dict["skip_reason"] = (
                                "Network error during member page retrieval"
                            )
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                        raise
                    elif ex.errorCode == PixivException.NO_IMAGES:
                        if result_dict is not None:
                            result_dict["status"] = "skipped"
                            result_dict["error_occurred"] = True
                            result_dict["anchor_found"] = False
                            result_dict["skip_reason"] = (
                                "Member has no images available"
                            )
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                        return
                    else:
                        if list_page is None:
                            list_page = ex.htmlPage
                        if list_page is not None:
                            PixivHelper.dump_html(
                                f"Dump for {member_id} Error Code {ex.errorCode}.html",
                                list_page,
                            )
                        if (
                            ex.errorCode == PixivException.USER_ID_NOT_EXISTS
                            or ex.errorCode == PixivException.USER_ID_SUSPENDED
                        ):
                            db.setIsDeletedFlagForMemberId(int(member_id))
                            PixivHelper.print_and_log(
                                "info",
                                f"Set IsDeleted for MemberId: {member_id} not exist.",
                            )
                            if result_dict is not None:
                                result_dict["status"] = "skipped"
                                result_dict["error_occurred"] = True
                                result_dict["skip_reason"] = (
                                    "Member ID not found or suspended on Pixiv"
                                )
                        if ex.errorCode == PixivException.OTHER_MEMBER_ERROR:
                            PixivHelper.print_and_log(None, ex.message)
                            caller.__errorList.append(
                                dict(
                                    type="Member",
                                    id=str(member_id),
                                    message=ex.message,
                                    exception=ex,
                                )
                            )
                            if result_dict is not None:
                                result_dict["status"] = "skipped"
                                result_dict["error_occurred"] = True
                                result_dict["skip_reason"] = (
                                    "Member ID not found or invalid on Pixiv"
                                )
                    return
                except AttributeError:
                    # Possible layout changes, try to dump the file below
                    raise
                except KeyboardInterrupt:
                    raise
                except BaseException:
                    exc_type, exc_value, exc_traceback = sys.exc_info()
                    traceback.print_exception(exc_type, exc_value, exc_traceback)
                    PixivHelper.print_and_log(
                        "error", f"Error at processing Artist Info: {sys.exc_info()}"
                    )
                    PixivHelper.print_delay(3)
                    continue

            PixivHelper.print_and_log(
                None,
                f'{Fore.LIGHTGREEN_EX}{"Member Name":14}:{Style.RESET_ALL} {artist.artistName}',
            )
            artist_name = artist.artistName
            PixivHelper.print_and_log(
                None,
                f'{Fore.LIGHTGREEN_EX}{"Member Avatar":14}:{Style.RESET_ALL} {artist.artistAvatar}',
            )
            PixivHelper.print_and_log(
                None,
                f'{Fore.LIGHTGREEN_EX}{"Member Token":14}:{Style.RESET_ALL} {artist.artistToken}',
            )
            PixivHelper.print_and_log(
                None,
                f'{Fore.LIGHTGREEN_EX}{"Member Backgrd":14}:{Style.RESET_ALL} {artist.artistBackground}',
            )
            print_offset_stop = (
                offset_stop
                if offset_stop < artist.totalImages and offset_stop != 0
                else artist.totalImages
            )
            PixivHelper.print_and_log(
                None,
                f"Processing images from {offset_start + 1} to {print_offset_stop} of {artist.totalImages}",
            )

            if max_pages is None:
                if artist.totalImages > 0:
                    max_pages = min((artist.totalImages // offset) + 2, 200)
                else:
                    max_pages = 200
                display_end = end_page if end_page > 0 else max_pages
                PixivHelper.print_and_log(None, f"Page {page} of {display_end}")

            if not artist.haveImages:
                PixivHelper.print_and_log("info", f"No image found for: {member_id}")
                db.updateLastDownloadDate(member_id)
                flag = False
                continue

            is_paginated = artist.totalImages > len(artist.imageList)

            if anchor_page_num is None and anchor_image_id is not None and is_paginated:
                pre_scan_success = False
                try:
                    PixivHelper.print_and_log(
                        "info",
                        f"Pre-scanning paginated endpoint for anchor {anchor_image_id}...",
                    )
                    scan_page = 1
                    max_scan_pages = 200
                    max_pre_scan_retries = 5
                    scan_success = False
                    scan_skip = False
                    while scan_page <= max_scan_pages:
                        scan_success = False
                        for scan_retry in range(max_pre_scan_retries):
                            try:
                                (
                                    scan_artist,
                                    _,
                                ) = PixivBrowserFactory.getBrowser().getMemberPage(
                                    member_id,
                                    scan_page,
                                    bookmark,
                                    tags,
                                    r18mode=config.r18mode,
                                    throw_empty_error=False,
                                    silent=True,
                                )
                                scan_success = True
                                break
                            except PixivException as e:
                                if e.errorCode == PixivException.SERVER_ERROR:
                                    if scan_retry < max_pre_scan_retries - 1:
                                        PixivHelper.print_and_log(
                                            "warn",
                                            f"Pre-scan page {scan_page} retry {scan_retry + 1}/{max_pre_scan_retries} for member_id={member_id}.",
                                        )
                                        PixivHelper.print_delay(3)
                                    else:
                                        scan_success = False
                                elif e.errorCode in (
                                    PixivException.USER_ID_NOT_EXISTS,
                                    PixivException.USER_ID_SUSPENDED,
                                ):
                                    scan_skip = True
                                    break
                                elif e.errorCode == PixivException.OTHER_MEMBER_ERROR:
                                    err_msg = str(e).lower()
                                    if any(
                                        kw in err_msg
                                        for kw in (
                                            "not found",
                                            "not exist",
                                            "no such user",
                                            "不存在",
                                            "封禁",
                                        )
                                    ):
                                        scan_skip = True
                                        break
                                    if scan_retry < max_pre_scan_retries - 1:
                                        PixivHelper.print_and_log(
                                            "warn",
                                            f"Pre-scan page {scan_page} retry {scan_retry + 1}/{max_pre_scan_retries} for member_id={member_id}.",
                                        )
                                        PixivHelper.print_delay(3)
                                else:
                                    if scan_retry < max_pre_scan_retries - 1:
                                        PixivHelper.print_and_log(
                                            "warn",
                                            f"Pre-scan page {scan_page} retry {scan_retry + 1}/{max_pre_scan_retries} for member_id={member_id}.",
                                        )
                                        PixivHelper.print_delay(3)
                            except Exception:
                                if scan_retry < max_pre_scan_retries - 1:
                                    PixivHelper.print_and_log(
                                        "warn",
                                        f"Pre-scan page {scan_page} retry {scan_retry + 1}/{max_pre_scan_retries} for member_id={member_id}.",
                                    )
                                    PixivHelper.print_delay(3)

                        if not scan_success:
                            break

                        if not scan_artist.haveImages:
                            break
                        image_ids = [int(i) for i in scan_artist.imageList]
                        if int(anchor_image_id) in image_ids:
                            anchor_page_num = scan_page
                            pre_scan_success = True
                            anchor_found = True
                            break
                        if scan_artist.isLastPage:
                            break
                        scan_page += 1

                    if scan_skip:
                        PixivHelper.print_and_log(
                            "warn",
                            f"Pre-scan detected member {member_id} does not exist or is suspended. Skipping.",
                        )
                        if result_dict is not None:
                            result_dict["status"] = "skipped"
                            result_dict["anchor_found"] = False
                            result_dict["error_occurred"] = True
                            result_dict["skip_reason"] = (
                                "Member ID not found or suspended on Pixiv"
                            )
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                        db.updateLastDownloadDate(member_id)
                        return

                    if scan_success and anchor_page_num is None:
                        pre_scan_success = True

                    if anchor_page_num is not None:
                        PixivHelper.print_and_log(
                            "info",
                            f"Anchor {anchor_image_id} found on page {anchor_page_num}.",
                        )
                    elif not pre_scan_success:
                        PixivHelper.print_and_log(
                            "warn",
                            f"Pre-scan failed for anchor {anchor_image_id} (member_id={member_id}) after {max_pre_scan_retries} retries. Will skip due to network errors.",
                        )
                        if result_dict is not None:
                            result_dict["status"] = "error"
                            result_dict["error_occurred"] = True
                            result_dict["skip_reason"] = (
                                "Network error during anchor pre-scan"
                            )
                            result_dict["anchor_found"] = False
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                        db.updateLastDownloadDate(member_id)
                        return
                    else:
                        if result_dict is not None:
                            result_dict["status"] = "skipped"
                            result_dict["anchor_found"] = False
                            result_dict["error_occurred"] = False
                            result_dict["skip_reason"] = "Anchor not found on any page"
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                        PixivHelper.print_and_log(
                            "warn",
                            f"Anchor {anchor_image_id} not found on any page for member_id={member_id}.",
                        )
                        return
                except PixivException as e:
                    if e.errorCode == PixivException.SERVER_ERROR:
                        if result_dict is not None:
                            result_dict["status"] = "error"
                            result_dict["error_occurred"] = True
                            result_dict["skip_reason"] = (
                                "Network error during anchor pre-scan"
                            )
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                        raise
                    PixivHelper.print_and_log(
                        "warn",
                        f"Pre-scan PixivException for member_id={member_id}: {e}. Will skip due to error.",
                    )
                    if result_dict is not None:
                        result_dict["status"] = "skipped"
                        result_dict["anchor_found"] = False
                        result_dict["error_occurred"] = True
                        result_dict["skip_reason"] = str(e)
                        result_dict["member_id"] = str(member_id)
                        result_dict["artist_name"] = artist_name
                    db.updateLastDownloadDate(member_id)
                    return
                except Exception as e:
                    PixivHelper.print_and_log(
                        "warn",
                        f"Pre-scan exception for member_id={member_id}: {e}. Will skip due to unexpected error.",
                    )
                    if result_dict is not None:
                        result_dict["status"] = "skipped"
                        result_dict["anchor_found"] = False
                        result_dict["error_occurred"] = True
                        result_dict["skip_reason"] = str(e)
                        result_dict["member_id"] = str(member_id)
                        result_dict["artist_name"] = artist_name
                    db.updateLastDownloadDate(member_id)
                    return

            if config.downloadAvatar and not is_avatar_downloaded:
                is_avatar_downloaded = process_avatar_bg(
                    caller, config, user_dir, notifier, artist
                )

            if config.autoAddMember:
                db.insertNewMember(int(member_id), member_token=artist.artistToken)

            db.updateMemberName(member_id, artist.artistName, artist.artistToken)

            result = PixivConstant.PIXIVUTIL_NOT_OK
            reversed_list = list(reversed(artist.imageList))

            if (
                anchor_image_id is not None
                and is_paginated
                and anchor_page_num is not None
            ):
                if page < anchor_page_num:
                    skip_old_images = False
                elif page == anchor_page_num:
                    skip_old_images = True
                else:
                    PixivHelper.print_and_log(
                        None,
                        f"Page {page} is after anchor page {anchor_page_num}, stopping pagination",
                    )
                    db.updateLastDownloadDate(member_id)
                    flag = False
                    continue
            elif is_paginated and anchor_image_id is not None:
                if not pre_scan_success:
                    PixivHelper.print_and_log(
                        "warn",
                        f"Pre-scan unsuccessful for anchor {anchor_image_id} (member_id={member_id}). Skipping due to network/error issues.",
                    )
                    if result_dict is not None:
                        result_dict["status"] = "skipped"
                        result_dict["error_occurred"] = True
                        result_dict["skip_reason"] = (
                            "Network error during anchor pre-scan"
                        )
                        result_dict["anchor_found"] = False
                        result_dict["member_id"] = str(member_id)
                        result_dict["artist_name"] = artist_name
                        result_dict["downloaded_count"] = 0
                        result_dict["skipped_count"] = 0
                        result_dict["last_downloaded_id"] = None
                        result_dict["last_downloaded_date"] = None
                        result_dict["file_names"] = []
                        result_dict["stopped"] = False
                        result_dict["anchor_updated"] = False
                        result_dict["anchor_image_id"] = (
                            str(anchor_image_id) if anchor_image_id else None
                        )
                    db.updateLastDownloadDate(member_id)
                    return
                else:
                    skip_old_images = True
            else:
                skip_old_images = anchor_image_id is not None

            for image_id in reversed_list:
                if stop_requested:
                    PixivHelper.print_and_log(
                        "info",
                        f"Stop requested, saving progress for member: {member_id}",
                    )
                    break

                if skip_old_images:
                    if int(image_id) == int(anchor_image_id):
                        skip_old_images = False
                        anchor_found = True
                        PixivHelper.print_and_log(
                            "info",
                            f"Skipping old images before anchor: {anchor_image_id}",
                        )
                    continue

                ui_prefix = f"{Fore.LIGHTGREEN_EX}[{no_of_images} of {artist.totalImages}]{Style.RESET_ALL} "
                # PixivHelper.print_and_log(None, ui_prefix)
                retry_count = 0
                img_failure_reasons = []
                while True:
                    try:
                        img_failure_reasons.clear()
                        if artist.totalImages > 0:
                            total_image_page_count = artist.totalImages
                            if offset_stop > 0 and offset_stop < total_image_page_count:
                                total_image_page_count = offset_stop
                            total_image_page_count = (
                                total_image_page_count - offset_start
                            )
                            # PixivHelper.safePrint("Total Images Offset = " + str(total_image_page_count))
                        else:
                            total_image_page_count = ((page - 1) * 20) + len(
                                artist.imageList
                            )
                        title_prefix_img = f"{title_prefix}MemberId: {member_id} Page: {page} Post {no_of_images}+{updated_limit_count} of {total_image_page_count}"
                        if not caller.DEBUG_SKIP_PROCESS_IMAGE:
                            file_count_ref[0] = 0
                            result = PixivImageHandler.process_image(
                                caller,
                                config,
                                artist,
                                image_id,
                                user_dir,
                                bookmark,
                                title_prefix=title_prefix_img,
                                bookmark_count=bookmark_count,
                                notifier=notifier,
                                ui_prefix=ui_prefix,
                                file_count_ref=file_count_ref,
                                file_names_ref=file_names_ref,
                                failure_reason_ref=img_failure_reasons,
                            )

                        break
                    except KeyboardInterrupt:
                        result = PixivConstant.PIXIVUTIL_KEYBOARD_INTERRUPT
                        break
                    except BaseException as ex:
                        if retry_count > config.retry:
                            # 判断是否为网络/代理错误——只有网络错误才弹窗让用户介入
                            is_network_error = (
                                isinstance(ex, PixivException)
                                and ex.errorCode == PixivException.SERVER_ERROR
                            ) or (
                                result_dict is not None
                                and isinstance(result_dict.get("skip_reason"), str)
                                and "Network" in result_dict.get("skip_reason", "")
                            )

                            if is_network_error:
                                PixivHelper.print_and_log(
                                    "warn",
                                    f"Network error on image_id={image_id} (member={member_id}), "
                                    f"auto-retry exhausted. Prompting user...",
                                )
                                print()
                                print("=" * 60)
                                print(
                                    f"[网络错误] image_id={image_id} "
                                    f"(member={member_id}) 自动重试已耗尽"
                                )
                                print("=" * 60)

                                # 延迟导入避免循环导入
                                import handler.PixivListHandler as PixivListHandler

                                action = PixivListHandler._prompt_user_network_action(
                                    f"{image_id} (member={member_id})",
                                    ex,
                                    config=config,
                                )

                                if action == "retry":
                                    PixivHelper.print_and_log(
                                        "info",
                                        f"User opted to retry image_id={image_id}. Resetting retry counter.",
                                    )
                                    retry_count = 0
                                    PixivHelper.print_delay(
                                        getattr(config, "retryWait", 2)
                                    )
                                    continue
                                elif action == "quit":
                                    PixivHelper.print_and_log(
                                        "warn",
                                        f"User opted to quit on network error at image_id={image_id}.",
                                    )
                                    raise KeyboardInterrupt()
                                # else: skip —— 落到下面的原有 return 逻辑
                                PixivHelper.print_and_log(
                                    "info",
                                    f"User opted to skip image_id={image_id} due to network error.",
                                )
                            else:
                                # 非网络错误（图片删除、IO错误等）：原有自动跳过逻辑不变
                                PixivHelper.print_and_log(
                                    "error", f"Giving up image_id: {image_id}"
                                )
                            # 修复: 此前直接 return 不填 result_dict,
                            # 导致上层走"下载返回空结果"路径,丢失已下载图片信息和 anchor 前移机会,
                            # 且 record 被错误标记为 skipped 而非 error。
                            # 现在填充 result_dict: anchor 前移到最后成功下载的图,
                            # 下次再运行时未下载的图片(包括失败的这张)会被重新下载。
                            if result_dict is not None:
                                result_dict["member_id"] = str(member_id)
                                result_dict["artist_name"] = artist_name
                                result_dict["downloaded_count"] = downloaded_count
                                result_dict["skipped_count"] = skipped_count
                                result_dict["last_downloaded_id"] = last_downloaded_id
                                result_dict["last_downloaded_date"] = last_downloaded_date
                                result_dict["file_names"] = list(file_names_ref)
                                result_dict["status"] = "error"
                                result_dict["stopped"] = False
                                result_dict["error_occurred"] = True
                                result_dict["anchor_found"] = anchor_found
                                result_dict["anchor_updated"] = (
                                    last_downloaded_id is not None
                                    and (
                                        anchor_image_id is None
                                        or last_downloaded_id != int(anchor_image_id)
                                    )
                                )
                                result_dict["anchor_image_id"] = (
                                    str(anchor_image_id) if anchor_image_id else None
                                )
                                result_dict["skip_reason"] = (
                                    "Image download failed after retries"
                                )
                                if (
                                    last_downloaded_id is not None
                                    and last_downloaded_date is None
                                ):
                                    try:
                                        import handler.PixivListHandler as PixivListHandler

                                        last_downloaded_date = (
                                            PixivListHandler._get_image_date(
                                                caller, last_downloaded_id
                                            )
                                        )
                                        result_dict["last_downloaded_date"] = (
                                            last_downloaded_date
                                        )
                                    except Exception:
                                        pass
                            # 当前 image 最终失败(重试耗尽或用户选择跳过),
                            # 上报到结果汇总;若后续整成员被重试并成功,这里不会到达。
                            if callbacks and callbacks.get("on_image_failed"):
                                reason = (
                                    img_failure_reasons[-1]
                                    if img_failure_reasons
                                    else str(ex)[:120]
                                )
                                try:
                                    callbacks["on_image_failed"](
                                        member_id, image_id, reason
                                    )
                                except Exception:
                                    pass
                            return
                        retry_count = retry_count + 1
                        PixivHelper.print_and_log(
                            None,
                            f"Stuff happened, trying again after 2 second ({retry_count})",
                        )
                        exc_type, exc_value, exc_traceback = sys.exc_info()
                        traceback.print_exception(exc_type, exc_value, exc_traceback)
                        PixivHelper.print_and_log(
                            "error",
                            f"Error at process_member(): {sys.exc_info()} Member Id: {member_id}",
                        )
                        PixivHelper.print_delay(2)

                no_of_images = no_of_images + 1
                if result == PixivConstant.PIXIVUTIL_NOT_OK:
                    # 图片下载失败(如 medium 页 SERVER_ERROR 被吞掉返回 NOT_OK)
                    page_failed_count = page_failed_count + 1
                    # 上报到结果汇总:只看最终结果——若后续重试成功,这里不会到达。
                    if callbacks and callbacks.get("on_image_failed"):
                        reason = (
                            img_failure_reasons[-1]
                            if img_failure_reasons
                            else "下载失败"
                        )
                        try:
                            callbacks["on_image_failed"](
                                member_id, image_id, reason
                            )
                        except Exception:
                            pass
                if result in (
                    PixivConstant.PIXIVUTIL_SKIP_DUPLICATE,
                    PixivConstant.PIXIVUTIL_SKIP_LOCAL_LARGER,
                    PixivConstant.PIXIVUTIL_SKIP_DUPLICATE_NO_WAIT,
                ):
                    if file_count_ref[0] > 0:
                        last_downloaded_id = int(image_id)
                    skipped_count = skipped_count + 1
                    updated_limit_count = updated_limit_count + 1
                    if (
                        config.checkUpdatedLimit != 0
                        and updated_limit_count >= config.checkUpdatedLimit
                    ):
                        PixivHelper.safePrint(f"Skipping member: {member_id}")
                        db.updateLastDownloadDate(member_id)
                        PixivBrowserFactory.getBrowser(config=config).clear_history()
                        if result_dict is not None:
                            result_dict["member_id"] = str(member_id)
                            result_dict["artist_name"] = artist_name
                            result_dict["downloaded_count"] = downloaded_count
                            result_dict["skipped_count"] = skipped_count
                            result_dict["last_downloaded_id"] = last_downloaded_id
                            result_dict["last_downloaded_date"] = last_downloaded_date
                            result_dict["file_names"] = list(file_names_ref)
                            result_dict["status"] = "completed"
                            result_dict["stopped"] = False
                            result_dict["error_occurred"] = False
                            result_dict["anchor_found"] = anchor_found
                            result_dict["anchor_updated"] = (
                                last_downloaded_id is not None
                                and (
                                    anchor_image_id is None
                                    or last_downloaded_id != int(anchor_image_id)
                                )
                            )
                            result_dict["anchor_image_id"] = (
                                str(anchor_image_id) if anchor_image_id else None
                            )
                            if (
                                last_downloaded_id is not None
                                and last_downloaded_date is None
                            ):
                                try:
                                    import handler.PixivListHandler as PixivListHandler

                                    last_downloaded_date = (
                                        PixivListHandler._get_image_date(
                                            caller, last_downloaded_id
                                        )
                                    )
                                    result_dict["last_downloaded_date"] = (
                                        last_downloaded_date
                                    )
                                except Exception:
                                    pass
                        return
                    gc.collect()
                    continue
                if result == PixivConstant.PIXIVUTIL_KEYBOARD_INTERRUPT:
                    if getattr(config, "unattendedMode", False):
                        # 无人值守：不阻塞询问，按"停止并保存进度"处理
                        PixivHelper.print_and_log(
                            "info",
                            f"Member: {member_id}, stopping and saving progress "
                            f"(unattended mode)",
                        )
                        stop_requested = True
                        flag = False
                        break
                    choice = input(
                        "Keyboard Interrupt detected, stop and save progress (Y/N)"
                    ).rstrip("\r")
                    if choice.upper() == "Y":
                        PixivHelper.print_and_log(
                            "info", f"Member: {member_id}, stopping and saving progress"
                        )
                        stop_requested = True
                        flag = False
                        break
                    else:
                        if file_count_ref[0] > 0:
                            last_downloaded_id = int(image_id)
                        downloaded_count = downloaded_count + file_count_ref[0]
                        continue
                # return code from process image
                if result == PixivConstant.PIXIVUTIL_SKIP_OLDER:
                    PixivHelper.print_and_log(
                        "info", "Reached older images, skippin to next member."
                    )
                    db.updateLastDownloadDate(member_id)
                    flag = False
                    break

                if file_count_ref[0] > 0:
                    last_downloaded_id = int(image_id)
                downloaded_count = downloaded_count + file_count_ref[0]
                PixivHelper.wait(result, config)

            if stop_requested:
                db.updateLastDownloadDate(member_id)
                flag = False
                break

            # 仅当本页无下载失败时,才把"本页零下载"判定为"后面都是已下载的旧图";
            # 若本页有失败图,继续翻页扫描,避免单张失败拖垮整作者。
            if (
                anchor_found
                and downloaded_count == page_start_downloaded_count
                and page_failed_count == 0
            ):
                PixivHelper.print_and_log(
                    None,
                    f"No new images after anchor on page {page}, stopping pagination",
                )
                db.updateLastDownloadDate(member_id)
                flag = False

            if artist.isLastPage:
                db.updateLastDownloadDate(member_id)
                PixivHelper.print_and_log(None, "Last Page")
                flag = False

            page = page + 1

            if max_pages is not None and page > max_pages:
                PixivHelper.print_and_log(
                    None,
                    f"Safety page limit reached ({max_pages}), stopping",
                )
                db.updateLastDownloadDate(member_id)
                flag = False
            elif end_page > 0 and page > end_page:
                PixivHelper.print_and_log(
                    None, f"Page limit reached (from endPage limit ={end_page})"
                )
                db.updateLastDownloadDate(member_id)
                flag = False
            elif config.numberOfPage > 0 and page > config.numberOfPage:
                PixivHelper.print_and_log(
                    None, f"Page limit reached (from config ={config.numberOfPage})"
                )
                flag = False

            del artist
            del list_page
            PixivBrowserFactory.getBrowser(config=config).clear_history()
            gc.collect()

        log_message = ""
        if last_downloaded_id is not None:
            final_image_id = last_downloaded_id
            db.updateLastDownloadedImage(member_id, final_image_id)
            log_message = f"last image_id: {final_image_id}"
        else:
            log_message = "no new images downloaded."

        if anchor_image_id is not None and not anchor_found:
            PixivHelper.print_and_log(
                "warn",
                f"Anchor {anchor_image_id} not found for member_id={member_id}.",
            )

        PixivHelper.print_and_log(
            "info", f"Member_id: {member_id} completed: {log_message}"
        )

        if result_dict is not None:
            result_dict["member_id"] = str(member_id)
            result_dict["artist_name"] = artist_name
            result_dict["downloaded_count"] = downloaded_count
            result_dict["skipped_count"] = skipped_count
            result_dict["last_downloaded_id"] = last_downloaded_id
            result_dict["last_downloaded_date"] = last_downloaded_date
            result_dict["file_names"] = list(file_names_ref)
            if anchor_image_id is not None and not anchor_found:
                result_dict["status"] = "skipped"
            else:
                result_dict["status"] = "completed"
            result_dict["stopped"] = stop_requested
            result_dict["error_occurred"] = False
            result_dict["anchor_found"] = anchor_found
            result_dict["anchor_updated"] = last_downloaded_id is not None and (
                anchor_image_id is None or last_downloaded_id != int(anchor_image_id)
            )
            result_dict["anchor_image_id"] = (
                str(anchor_image_id) if anchor_image_id else None
            )
            if last_downloaded_id is not None and last_downloaded_date is None:
                try:
                    import handler.PixivListHandler as PixivListHandler

                    last_downloaded_date = PixivListHandler._get_image_date(
                        caller, last_downloaded_id
                    )
                    result_dict["last_downloaded_date"] = last_downloaded_date
                except Exception:
                    pass
    except KeyboardInterrupt:
        if result_dict is not None:
            result_dict["member_id"] = str(member_id)
            result_dict["artist_name"] = artist_name
            result_dict["downloaded_count"] = downloaded_count
            result_dict["skipped_count"] = skipped_count
            result_dict["last_downloaded_id"] = last_downloaded_id
            result_dict["last_downloaded_date"] = last_downloaded_date
            result_dict["file_names"] = list(file_names_ref)
            result_dict["status"] = "interrupted"
            result_dict["stopped"] = True
            result_dict["error_occurred"] = False
            result_dict["anchor_found"] = anchor_found
            result_dict["anchor_updated"] = last_downloaded_id is not None and (
                anchor_image_id is None or last_downloaded_id != int(anchor_image_id)
            )
            result_dict["anchor_image_id"] = (
                str(anchor_image_id) if anchor_image_id else None
            )
            if last_downloaded_id is not None and last_downloaded_date is None:
                try:
                    import handler.PixivListHandler as PixivListHandler

                    last_downloaded_date = PixivListHandler._get_image_date(
                        caller, last_downloaded_id
                    )
                    result_dict["last_downloaded_date"] = last_downloaded_date
                except Exception:
                    pass
        raise
    except Exception:
        exc_type, exc_value, exc_traceback = sys.exc_info()
        traceback.print_exception(exc_type, exc_value, exc_traceback)
        PixivHelper.print_and_log(
            "error", f"Error at process_member(): {sys.exc_info()}"
        )
        if result_dict is not None:
            result_dict["member_id"] = str(member_id)
            result_dict["artist_name"] = artist_name
            result_dict["downloaded_count"] = downloaded_count
            result_dict["skipped_count"] = skipped_count
            result_dict["last_downloaded_id"] = last_downloaded_id
            result_dict["last_downloaded_date"] = last_downloaded_date
            result_dict["file_names"] = list(file_names_ref)
            result_dict["status"] = "error"
            result_dict["stopped"] = False
            result_dict["error_occurred"] = True
            result_dict["anchor_found"] = anchor_found
            result_dict["anchor_updated"] = last_downloaded_id is not None and (
                anchor_image_id is None or last_downloaded_id != int(anchor_image_id)
            )
            result_dict["anchor_image_id"] = (
                str(anchor_image_id) if anchor_image_id else None
            )
            if last_downloaded_id is not None and last_downloaded_date is None:
                try:
                    import handler.PixivListHandler as PixivListHandler

                    last_downloaded_date = PixivListHandler._get_image_date(
                        caller, last_downloaded_id
                    )
                    result_dict["last_downloaded_date"] = last_downloaded_date
                except Exception:
                    pass
        try:
            if list_page is not None:
                dump_filename = f"Error page for member {member_id} at page {page}.html"
                PixivHelper.dump_html(dump_filename, list_page)
                PixivHelper.print_and_log("error", f"Dumping html to: {dump_filename}")
        except BaseException:
            PixivHelper.print_and_log(
                "error", f"Cannot dump page for member_id: {member_id}"
            )
        raise


def process_avatar_bg(caller, config, user_dir, notifier, artist):
    if user_dir == "":
        target_dir = config.rootDirectory
    else:
        target_dir = user_dir

    filename_avatar, filename_bg = PixivHelper.create_avabg_filename(
        artist, target_dir, config
    )
    if not caller.DEBUG_SKIP_PROCESS_IMAGE:
        if artist.artistAvatar.find("no_profile") == -1:
            PixivHelper.print_and_log(
                "info", f"Getting member's avatar from {artist.artistAvatar}."
            )
            PixivDownloadHandler.download_image(
                caller,
                artist.artistAvatar,
                filename_avatar,
                "https://www.pixiv.net/",
                config.overwrite,
                config.retry,
                config.backupOldFile,
                notifier=notifier,
            )
        # Issue #508
        if artist.artistBackground is not None and artist.artistBackground.startswith(
            "http"
        ):
            PixivHelper.print_and_log(
                "info", f"Getting member's background from {artist.artistBackground}."
            )
            PixivDownloadHandler.download_image(
                caller,
                artist.artistBackground,
                filename_bg,
                "https://www.pixiv.net/",
                config.overwrite,
                config.retry,
                config.backupOldFile,
                notifier=notifier,
            )
    return True
