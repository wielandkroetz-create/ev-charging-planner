import {
  ChangeDetectorRef,
  Component,
  inject,
  signal
} from '@angular/core';

import {
  DecimalPipe
} from '@angular/common';

import {
  FormsModule
} from '@angular/forms';

import {
  HttpErrorResponse
} from '@angular/common/http';

import {
  BaseChartDirective
} from 'ng2-charts';

import {
  Chart,
  ChartConfiguration,
  registerables
} from 'chart.js';

import {
  finalize
} from 'rxjs/operators';

import {
  DataSourceInformation,
  DayAheadResponse,
  OptimizationRequest,
  OptimizationResponse,
  PlannerService,
  PriceSlot
} from './services/planner.service';


Chart.register(...registerables);


type BackendStatus =
  | 'starting'
  | 'ready'
  | 'loading-prices'
  | 'optimizing'
  | 'unavailable';


@Component({
  selector: 'app-root',

  imports: [
    FormsModule,
    BaseChartDirective,
    DecimalPipe
  ],

  templateUrl: './app.html',
  styleUrl: './app.css'
})
export class App {

  private readonly planner = inject(
    PlannerService
  );

  private readonly changeDetector = inject(
    ChangeDetectorRef
  );

  protected readonly title = signal(
    'ev-charging-planner'
  );


  /*
   * Eingabefelder
   */

  energyKwh = 35;

  chargingPowerKw = 11;

  providerMarkupCt = 2.5;

  optimizationMethod:
    | 'lowest-cost'
    | 'balanced'
    | 'early-finish' =
      'lowest-cost';

  departureTime = '07:00';

  maxInterruptions = 1;


  /*
   * Status
   */

  backendStatus: BackendStatus =
    'starting';

  statusMessage =
    'Backend wird gestartet …';

  errorMessage = '';

  isLoadingPrices = false;

  isOptimizing = false;


  /*
   * Day-Ahead-Preisdaten
   */

  prices: PriceSlot[] = [];

  deliveryDate = '';

  biddingZone = 'DE-LU';

  dataStatus = '';

  dataStatusLabel = '';

  dataMessage = '';

  sourceInformation:
    DataSourceInformation | null = null;


  /*
   * Optimierungsergebnis
   */

  optimizationResult:
    OptimizationResponse | null = null;

  selectedSlots: number[] = [];


  /*
   * Diagramm
   */

  chartData:
    ChartConfiguration<'line'>['data'] = {

      labels: [],

      datasets: []

    };


  chartOptions:
    ChartConfiguration<'line'>['options'] = {

      responsive: true,

      maintainAspectRatio: false,

      interaction: {
        mode: 'index',
        intersect: false
      },

      plugins: {

        legend: {
          display: true,
          position: 'bottom'
        },

        tooltip: {

          callbacks: {

            label: context => {

              const value =
                context.parsed.y;

              if (value === null) {
                return '';
              }

              return (
                `${context.dataset.label}: ` +
                `${value.toFixed(3)} ct/kWh`
              );

            }

          }

        }

      },

      scales: {

        x: {

          ticks: {
            autoSkip: true,
            maxTicksLimit: 12,
            maxRotation: 0,
            minRotation: 0
          },

          title: {
            display: true,
            text: 'Uhrzeit'
          }

        },

        y: {

          beginAtZero: false,

          title: {
            display: true,
            text: 'Preis (ct/kWh)'
          },

          ticks: {

            callback: value =>
              Number(value).toFixed(1)

          }

        }

      }

    };


  constructor() {
    this.initializeApplication();
  }


  /*
   * Abgeleitete Werte für app.html
   */

  get isBusy(): boolean {

    return (
      this.backendStatus === 'starting'
      || this.backendStatus ===
        'loading-prices'
      || this.backendStatus ===
        'optimizing'
      || this.isLoadingPrices
      || this.isOptimizing
    );

  }


  get optimizeButtonText(): string {

    if (
      this.backendStatus === 'starting'
    ) {
      return 'Backend wird gestartet …';
    }

    if (
      this.backendStatus ===
      'loading-prices'
    ) {
      return 'Preisdaten werden geladen …';
    }

    if (this.isOptimizing) {
      return 'Optimierung läuft …';
    }

    return 'Ladeplan optimieren';

  }


  get backendReady(): boolean {

    return (
      this.backendStatus === 'ready'
    );

  }


  get actualChargingEndTime(): string {

    const slots =
      this.optimizationResult
        ?.selectedSlots;

    if (
      !slots
      || slots.length === 0
    ) {
      return '';
    }

    const lastSlot =
      slots[slots.length - 1];

    return this.addMinutesToTime(
      lastSlot.time,
      15
    );

  }


  get chargingBlockCount(): number {

    const result =
      this.optimizationResult;

    if (
      !result
      || result.selectedSlots.length === 0
    ) {
      return 0;
    }

    return (
      result.actualInterruptions + 1
    );

  }


  /*
   * Anwendung starten
   */

  private initializeApplication(): void {

    this.backendStatus = 'starting';

    this.statusMessage =
      'Backend wird gestartet …';

    this.errorMessage = '';

    this.planner.checkHealth()
      .subscribe({

        next: response => {

          if (
            response.status !== 'healthy'
          ) {

            this.backendStatus =
              'unavailable';

            this.statusMessage =
              'Backend ist nicht bereit';

            this.errorMessage =
              'Das Backend hat keinen gültigen Gesundheitsstatus gemeldet.';

            this.changeDetector
              .detectChanges();

            return;

          }

          this.backendStatus = 'ready';

          this.statusMessage =
            'Backend bereit';

          this.changeDetector
            .detectChanges();

          this.loadPrices();

        },

        error: error => {

          this.handleBackendError(
            error,
            'Das Backend konnte nicht gestartet werden.'
          );

          this.changeDetector
            .detectChanges();

        }

      });

  }


  /*
   * Day-Ahead-Preise laden
   */

  loadPrices(
    refresh = false
  ): void {

    if (this.isLoadingPrices) {
      return;
    }

    this.isLoadingPrices = true;

    this.backendStatus =
      'loading-prices';

    this.statusMessage =
      'Day-Ahead-Preise werden geladen …';

    this.errorMessage = '';

    this.changeDetector
      .detectChanges();

    this.planner.getPrices(refresh)
      .pipe(

        finalize(() => {

          this.isLoadingPrices = false;

          this.changeDetector
            .detectChanges();

        })

      )
      .subscribe({

        next: response => {

          this.applyDayAheadResponse(
            response
          );

          this.backendStatus = 'ready';

          this.statusMessage =
            'Backend bereit';

          this.changeDetector
            .detectChanges();

        },

        error: error => {

          this.handleBackendError(
            error,
            'Die Day-Ahead-Preise konnten nicht geladen werden.'
          );

          this.changeDetector
            .detectChanges();

        }

      });

  }


  private applyDayAheadResponse(
    response: DayAheadResponse
  ): void {

    this.prices =
      response.prices ?? [];

    this.deliveryDate =
      response.deliveryDate ?? '';

    this.biddingZone =
      response.biddingZone ?? 'DE-LU';

    this.dataStatus =
      response.dataStatus ?? '';

    this.dataStatusLabel =
      this.createDataStatusLabel(
        this.dataStatus
      );

    this.dataMessage =
      response.message ?? '';

    this.sourceInformation =
      response.source ?? null;

    /*
     * Bei einer neuen Preiskurve wird ein
     * vorheriges Optimierungsergebnis verworfen.
     */
    this.optimizationResult = null;

    this.selectedSlots = [];

    this.updateChart();

  }


  /*
   * Ladeoptimierung
   */

  optimize(): void {

    if (
      this.isOptimizing
      || this.isLoadingPrices
      || !this.backendReady
    ) {
      return;
    }

    this.errorMessage = '';

    if (!this.validateInputs()) {

      this.changeDetector
        .detectChanges();

      return;

    }

    this.isOptimizing = true;

    this.backendStatus =
      'optimizing';

    this.statusMessage =
      'Optimierung läuft …';

    this.changeDetector
      .detectChanges();

    const payload:
      OptimizationRequest = {

        energyKwh:
          Number(this.energyKwh),

        chargingPowerKw:
          Number(this.chargingPowerKw),

        providerMarkupCt:
          Number(
            this.providerMarkupCt
          ),

        optimizationMethod:
          this.optimizationMethod,

        departureTime:
          this.departureTime,

        maxInterruptions:
          Number(
            this.maxInterruptions
          )

      };


    this.planner.optimize(payload)
      .pipe(

        finalize(() => {

          this.isOptimizing = false;

          this.changeDetector
            .detectChanges();

        })

      )
      .subscribe({

        next: response => {

          this.applyOptimizationResponse(
            response
          );

          this.backendStatus = 'ready';

          this.statusMessage =
            'Optimierung abgeschlossen';

          this.changeDetector
            .detectChanges();

        },

        error: error => {

          this.handleBackendError(
            error,
            'Die Optimierung konnte nicht durchgeführt werden.'
          );

          this.changeDetector
            .detectChanges();

        }

      });

  }


  private applyOptimizationResponse(
    response: OptimizationResponse
  ): void {

    this.optimizationResult =
      response;

    this.selectedSlots = (
      response.selectedSlots ?? []
    ).map(
      slot => slot.slot
    );

    /*
     * Die Optimierungsantwort enthält die verwendete
     * Preiskurve. Dadurch bleibt das Diagramm mit dem
     * Ergebnis synchron.
     */
    if (
      response.prices
      && response.prices.length > 0
    ) {

      this.prices =
        response.prices;

    }

    if (response.marketData) {

      this.deliveryDate =
        response.marketData
          .deliveryDate
        ?? this.deliveryDate;

      this.biddingZone =
        response.marketData
          .biddingZone
        ?? this.biddingZone;

      this.dataStatus =
        response.marketData
          .dataStatus
        ?? this.dataStatus;

      this.dataStatusLabel =
        this.createDataStatusLabel(
          this.dataStatus
        );

      this.sourceInformation =
        response.marketData.source
        ?? this.sourceInformation;

    }

    this.updateChart();

  }


  /*
   * Diagramm aktualisieren
   */

  private updateChart(): void {

    const labels =
      this.prices.map(
        price => price.time
      );

    const marketPrices =
      this.prices.map(
        price => price.priceCt
      );

    const chargingOverlay:
      Array<number | null> =
        this.prices.map(
          price =>
            this.selectedSlots.includes(
              price.slot
            )
              ? price.priceCt
              : null
        );


    this.chartData = {

      labels,

      datasets: [

        {
          label:
            'Day-Ahead-Preis',

          data:
            marketPrices,

          borderColor:
            '#0078d4',

          backgroundColor:
            'rgba(0, 120, 212, 0.12)',

          fill: true,

          tension: 0.2,

          pointRadius: 0,

          pointHoverRadius: 4,

          borderWidth: 2,

          order: 2
        },

        {
          label:
            'Ausgewählte Ladezeit',

          data:
            chargingOverlay,

          borderColor:
            '#28a745',

          backgroundColor:
            'rgba(40, 167, 69, 0.35)',

          fill: false,

          tension: 0,

          spanGaps: false,

          pointRadius: 4,

          pointHoverRadius: 6,

          pointBackgroundColor:
            '#28a745',

          pointBorderColor:
            '#ffffff',

          pointBorderWidth: 1,

          borderWidth: 7,

          order: 1
        }

      ]

    };

  }


  /*
   * Eingaben prüfen
   */

  private validateInputs(): boolean {

    const energy =
      Number(this.energyKwh);

    const chargingPower =
      Number(this.chargingPowerKw);

    const markup =
      Number(this.providerMarkupCt);

    const interruptions =
      Number(this.maxInterruptions);


    if (
      !Number.isFinite(energy)
      || energy <= 0
      || energy > 200
    ) {

      this.errorMessage =
        'Die zu ladende Energie muss zwischen 0 und 200 kWh liegen.';

      return false;

    }


    if (
      !Number.isFinite(
        chargingPower
      )
      || chargingPower <= 0
    ) {

      this.errorMessage =
        'Die Ladeleistung muss größer als 0 kW sein.';

      return false;

    }


    if (
      !Number.isFinite(markup)
      || markup < 0
    ) {

      this.errorMessage =
        'Der Anbieteraufschlag darf nicht negativ sein.';

      return false;

    }


    if (
      !Number.isInteger(
        interruptions
      )
      || interruptions < 0
    ) {

      this.errorMessage =
        'Die maximale Anzahl der Unterbrechungen ist ungültig.';

      return false;

    }


    if (
      !/^\d{2}:\d{2}$/.test(
        this.departureTime
      )
    ) {

      this.errorMessage =
        'Die Abfahrtszeit ist ungültig.';

      return false;

    }


    const [
      hourText,
      minuteText
    ] = this.departureTime.split(':');

    const hour =
      Number(hourText);

    const minute =
      Number(minuteText);


    if (
      hour < 0
      || hour > 23
      || ![
        0,
        15,
        30,
        45
      ].includes(minute)
    ) {

      this.errorMessage =
        'Die Abfahrtszeit muss im 15-Minuten-Raster liegen.';

      return false;

    }

    return true;

  }


  /*
   * Fehlerbehandlung
   */

  private handleBackendError(
    error: unknown,
    fallbackMessage: string
  ): void {

    this.backendStatus =
      'unavailable';

    this.statusMessage =
      'Backend vorübergehend nicht erreichbar';

    this.errorMessage =
      this.extractErrorMessage(
        error,
        fallbackMessage
      );

    console.error(
      fallbackMessage,
      error
    );

  }


  private extractErrorMessage(
    error: unknown,
    fallbackMessage: string
  ): string {

    if (
      error instanceof
      HttpErrorResponse
    ) {

      const backendDetail =
        error.error?.detail;


      if (
        typeof backendDetail ===
        'string'
      ) {

        return backendDetail;

      }


      if (
        backendDetail?.message
        && typeof
          backendDetail.message
          === 'string'
      ) {

        return backendDetail.message;

      }


      if (error.status === 0) {

        return (
          'Das Backend wird möglicherweise noch gestartet. ' +
          'Bitte einen Moment warten und erneut versuchen.'
        );

      }


      if (error.status === 404) {

        return (
          'Die Day-Ahead-Preise für den nächsten Tag ' +
          'sind noch nicht veröffentlicht.'
        );

      }


      if (error.status === 429) {

        return (
          'Die Datenquelle hat zu viele Anfragen erhalten. ' +
          'Bitte später erneut versuchen.'
        );

      }


      if (error.status >= 500) {

        return (
          'Das Backend oder die externe Datenquelle ' +
          'ist vorübergehend nicht verfügbar.'
        );

      }

    }

    return fallbackMessage;

  }


  /*
   * Hilfsfunktionen
   */

  private createDataStatusLabel(
    status: string
  ): string {

    switch (status) {

      case 'live':
        return 'Live-Daten';

      case 'cache-fresh':
        return 'Aktuelle Cache-Daten';

      case 'cache-stale':
        return 'Ältere Cache-Daten';

      default:
        return status || 'Unbekannt';

    }

  }


  private addMinutesToTime(
    time: string,
    minutesToAdd: number
  ): string {

    const [
      hourText,
      minuteText
    ] = time.split(':');

    const hour =
      Number(hourText);

    const minute =
      Number(minuteText);


    if (
      !Number.isFinite(hour)
      || !Number.isFinite(minute)
    ) {

      return time;

    }


    const totalMinutes =
      (
        hour * 60
        + minute
        + minutesToAdd
      )
      % (24 * 60);

    const resultHour =
      Math.floor(
        totalMinutes / 60
      );

    const resultMinute =
      totalMinutes % 60;


    return (
      `${resultHour
        .toString()
        .padStart(2, '0')}:` +
      `${resultMinute
        .toString()
        .padStart(2, '0')}`
    );

  }

}