import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import timezone from "dayjs/plugin/timezone";

dayjs.extend(utc);
dayjs.extend(timezone);

export const formatDateTime = (utcString: string): string =>
    dayjs.utc(utcString).tz("Asia/Seoul").format("YYYY-MM-DD HH:mm:ss");

export const formatDate = (utcString: string): string =>
    dayjs.utc(utcString).tz("Asia/Seoul").format("YYYY-MM-DD");

export const formatTime = (utcString: string): string =>
    dayjs.utc(utcString).tz("Asia/Seoul").format("HH:mm:ss");
